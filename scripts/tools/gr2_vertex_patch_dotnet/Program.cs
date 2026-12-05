using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;

// Patches a Granny model in place (via the Granny SDK data-tree
// writer, never hex editing):
//   1. rewrites the named mesh vertex Position triples with the precomputed
//      heavy-cannon positions (topology/weights/UVs/normals untouched)
//   2. scales cannon-chain bone rest local translations and recomputes the
//      affected inverse-world matrices (values precomputed by
//      scripts/tools/gr2_part_edit.py, including bone-local scales)
//   3. refreshes the mesh bone-binding OBBs for the enlarged geometry
// The vertex stride is discovered by matching the official vertex buffer
// against official_positions.bin (Position is always the first component);
// the output is re-read and fully verified before success.
internal static class Program
{
    private const string GrannyDll = "granny2.dll";
    private const int Sections = 8;
    private const int BoneSize = 152;
    private const int BoneTransformFlagsOffset = 8;
    private const int BonePositionOffset = 12;
    private const int BoneOrientationOffset = 24;
    private const int BoneInverseWorldOffset = 76;
    private const int BoneBindingSize = 36;
    private const int BindingObbMinOffset = 4;
    private const int BindingObbMaxOffset = 16;

    [StructLayout(LayoutKind.Sequential)]
    private struct Variant
    {
        public IntPtr Type, Object;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Mesh
    {
        public IntPtr Name, PrimaryVertexData;
        public int MorphTargetCount;
        public IntPtr MorphTargets;
        public IntPtr PrimaryTopology;
        public int MaterialBindingCount;
        public IntPtr MaterialBindings;
        public int BoneBindingCount;
        public IntPtr BoneBindings;
        public Variant ExtendedData;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct FileInfo
    {
        public IntPtr ArtToolInfo, ExporterInfo, FromFileName;
        public int TextureCount;
        public IntPtr Textures;
        public int MaterialCount;
        public IntPtr Materials;
        public int SkeletonCount;
        public IntPtr Skeletons;
        public int VertexDataCount;
        public IntPtr VertexDatas;
        public int TriTopologyCount;
        public IntPtr TriTopologies;
        public int MeshCount;
        public IntPtr Meshes;
        public int ModelCount;
        public IntPtr Models;
        public int TrackGroupCount;
        public IntPtr TrackGroups;
        public int AnimationCount;
        public IntPtr Animations;
        public Variant ExtendedData;
    }

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern IntPtr GrannyReadEntireFile(string path);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyGetFileInfo(IntPtr file);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyGetDataTreeFromFile(IntPtr file, out Variant root);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern uint GrannyGetFileTypeTag(IntPtr file);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyBeginFileDataTreeWriting(IntPtr type, IntPtr obj, int typeSection, int objectSection);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    [return: MarshalAs(UnmanagedType.I1)]
    private static extern bool GrannyWriteDataTreeToFile(IntPtr writer, uint tag, IntPtr magic, string output, int sections);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyEndFileDataTreeWriting(IntPtr writer);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyFreeFile(IntPtr file);
    [DllImport("kernel32.dll", CharSet = CharSet.Ansi)]
    private static extern IntPtr GetModuleHandle(string name);
    [DllImport("kernel32.dll", CharSet = CharSet.Ansi)]
    private static extern IntPtr GetProcAddress(IntPtr module, string name);
    [DllImport("kernel32.dll")]
    [return: MarshalAs(UnmanagedType.I1)]
    private static extern bool IsBadReadPtr(IntPtr ptr, UIntPtr size);

    private static IntPtr PtrAt(IntPtr array, int index) => Marshal.ReadIntPtr(array, index * IntPtr.Size);
    private static string Str(IntPtr p) => p == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(p) ?? "";
    private static string Sha(string p) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(p)));

    private static IntPtr GrannyMagic()
    {
        IntPtr e = GetProcAddress(GetModuleHandle(GrannyDll), "GrannyGRNFileMV_ThisPlatform");
        if (e == IntPtr.Zero) throw new EntryPointNotFoundException("GrannyGRNFileMV_ThisPlatform");
        return Marshal.ReadIntPtr(e);
    }

    private sealed class Params
    {
        public required string mesh;
        public required int vertex_count;
        public required List<BoneEdit> bone_edits;
        public List<BoneOrientationEdit> bone_orientation_edits { get; set; } = new();
        public required List<IwUpdate> inverse_world_updates;
        public required List<ObbUpdate> obb_updates;
    }

    private sealed class BoneEdit
    {
        public required int index;
        public required string name;
        public required float[] new_local_position;
    }

    private sealed class BoneOrientationEdit
    {
        public required int index;
        public required string name;
        public required float[] new_local_orientation_xyzw;
    }

    private sealed class IwUpdate
    {
        public required int index;
        public required string name;
        public required float[] iw_stored;
    }

    private sealed class ObbUpdate
    {
        public required string bone_name;
        public required float[] obb_min;
        public required float[] obb_max;
    }

    private static float[] ReadBin(string path, int expectedFloats)
    {
        byte[] bytes = File.ReadAllBytes(path);
        if (bytes.Length != expectedFloats * 4)
        {
            throw new InvalidDataException($"{path}: expected {expectedFloats * 4} bytes, got {bytes.Length}");
        }
        var values = new float[expectedFloats];
        Buffer.BlockCopy(bytes, 0, values, 0, bytes.Length);
        return values;
    }

    private static double MaxPositionError(IntPtr vertices, int count, int stride, float[] reference)
    {
        double error = 0;
        for (int i = 0; i < count; i++)
        {
            IntPtr addr = IntPtr.Add(vertices, i * stride);
            if (IsBadReadPtr(addr, (UIntPtr)12)) return double.MaxValue;
            for (int c = 0; c < 3; c++)
            {
                float value = Marshal.PtrToStructure<float>(IntPtr.Add(addr, c * 4));
                error = Math.Max(error, Math.Abs(value - reference[i * 3 + c]));
            }
        }
        return error;
    }

    private static (IntPtr vertices, int count, int stride) FindVertexBuffer(
        FileInfo info, string meshName, float[] officialPositions, out IntPtr meshAddr, out Mesh mesh)
    {
        for (int i = 0; i < info.MeshCount; i++)
        {
            IntPtr addr = PtrAt(info.Meshes, i);
            var m = Marshal.PtrToStructure<Mesh>(addr);
            if (Str(m.Name) != meshName) continue;
            IntPtr vd = m.PrimaryVertexData;
            int count = Marshal.ReadInt32(vd, 4);
            if (count != officialPositions.Length / 3)
            {
                throw new InvalidDataException($"vertex data contract changed: count={count}");
            }
            // The Vertices pointer offset differs between GR2 generations
            // (older files lack the component-name pair); the position-match
            // below identifies exactly one (offset, stride) pair.
            var matches = new List<(int offset, int stride)>();
            foreach (int offset in new[] { 8, 12, 16, 20 })
            {
                IntPtr vertices = Marshal.ReadIntPtr(vd, offset);
                if (vertices == IntPtr.Zero || vertices.ToInt32() < 0x10000) continue;
                if (IsBadReadPtr(vertices, (UIntPtr)12)) continue;
                for (int stride = 12; stride <= 96; stride += 4)
                {
                    IntPtr last = IntPtr.Add(vertices, (count - 1) * stride + 8);
                    if (IsBadReadPtr(last, (UIntPtr)4)) continue;
                    if (MaxPositionError(vertices, count, stride, officialPositions) < 1e-4)
                    {
                        matches.Add((offset, stride));
                    }
                }
            }
            if (matches.Count != 1)
            {
                throw new InvalidDataException($"vertex buffer discovery failed: candidates=[{string.Join(";", matches)}]");
            }
            meshAddr = addr;
            mesh = m;
            IntPtr found = Marshal.ReadIntPtr(vd, matches[0].offset);
            Console.Error.WriteLine($"vertex buffer: offset={matches[0].offset} stride={matches[0].stride} count={count}");
            return (found, count, matches[0].stride);
        }
        throw new InvalidDataException($"mesh not found: {meshName}");
    }

    private static void WritePositions(IntPtr vertices, int count, int stride, float[] positions)
    {
        for (int i = 0; i < count; i++)
        {
            IntPtr addr = IntPtr.Add(vertices, i * stride);
            for (int c = 0; c < 3; c++)
            {
                Marshal.StructureToPtr(positions[i * 3 + c], IntPtr.Add(addr, c * 4), false);
            }
        }
    }

    private static void ApplyBoneEdits(FileInfo info, Params prm)
    {
        IntPtr skel = PtrAt(info.Skeletons, 0);
        int boneCount = Marshal.ReadInt32(skel, 4);
        IntPtr bones = Marshal.ReadIntPtr(skel, 8);
        foreach (var edit in prm.bone_edits)
        {
            if (edit.index >= boneCount) throw new InvalidDataException($"bone index out of range: {edit.index}");
            IntPtr addr = IntPtr.Add(bones, edit.index * BoneSize);
            string name = Str(Marshal.ReadIntPtr(addr, 0));
            if (name != edit.name) throw new InvalidDataException($"bone {edit.index}: expected {edit.name}, found {name}");
            int flags = Marshal.ReadInt32(IntPtr.Add(addr, BoneTransformFlagsOffset));
            if ((flags & 1) == 0) Marshal.WriteInt32(IntPtr.Add(addr, BoneTransformFlagsOffset), flags | 1);
            for (int c = 0; c < 3; c++)
            {
                Marshal.StructureToPtr(edit.new_local_position[c], IntPtr.Add(addr, BonePositionOffset + c * 4), false);
            }
        }
        foreach (var edit in prm.bone_orientation_edits)
        {
            if (edit.index < 0 || edit.index >= boneCount) throw new InvalidDataException($"bone index out of range: {edit.index}");
            IntPtr addr = IntPtr.Add(bones, edit.index * BoneSize);
            string name = Str(Marshal.ReadIntPtr(addr, 0));
            if (name != edit.name) throw new InvalidDataException($"bone {edit.index}: expected {edit.name}, found {name}");
            if (edit.new_local_orientation_xyzw.Length != 4) throw new InvalidDataException($"bone {edit.name}: quaternion must have four components");
            double norm = Math.Sqrt(edit.new_local_orientation_xyzw.Sum(v => v * v));
            if (!double.IsFinite(norm) || Math.Abs(norm - 1.0) > 1e-4) throw new InvalidDataException($"bone {edit.name}: quaternion is not normalized");
            int flags = Marshal.ReadInt32(IntPtr.Add(addr, BoneTransformFlagsOffset));
            if ((flags & 2) == 0) Marshal.WriteInt32(IntPtr.Add(addr, BoneTransformFlagsOffset), flags | 2);
            for (int c = 0; c < 4; c++)
            {
                Marshal.StructureToPtr(edit.new_local_orientation_xyzw[c], IntPtr.Add(addr, BoneOrientationOffset + c * 4), false);
            }
        }
        foreach (var update in prm.inverse_world_updates)
        {
            IntPtr addr = IntPtr.Add(bones, update.index * BoneSize);
            string name = Str(Marshal.ReadIntPtr(addr, 0));
            if (name != update.name) throw new InvalidDataException($"bone {update.index}: expected {update.name}, found {name}");
            for (int c = 0; c < 16; c++)
            {
                Marshal.StructureToPtr(update.iw_stored[c], IntPtr.Add(addr, BoneInverseWorldOffset + c * 4), false);
            }
        }
    }

    private static void ApplyObbUpdates(Mesh mesh, Params prm)
    {
        foreach (var update in prm.obb_updates)
        {
            bool found = false;
            for (int i = 0; i < mesh.BoneBindingCount; i++)
            {
                IntPtr addr = IntPtr.Add(mesh.BoneBindings, i * BoneBindingSize);
                if (Str(Marshal.ReadIntPtr(addr, 0)) != update.bone_name) continue;
                for (int c = 0; c < 3; c++)
                {
                    Marshal.StructureToPtr(update.obb_min[c], IntPtr.Add(addr, BindingObbMinOffset + c * 4), false);
                    Marshal.StructureToPtr(update.obb_max[c], IntPtr.Add(addr, BindingObbMaxOffset + c * 4), false);
                }
                found = true;
                break;
            }
            if (!found) throw new InvalidDataException($"bone binding not found: {update.bone_name}");
        }
    }

    private static void VerifyOutput(string outputPath, Params prm, float[] patchedPositions, int expectedStride,
        Dictionary<string, int> meshCounts, int boneCount)
    {
        IntPtr file = GrannyReadEntireFile(outputPath);
        if (file == IntPtr.Zero) throw new InvalidDataException("verification reread failed");
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            if (info.MeshCount != meshCounts.Count || info.SkeletonCount != 1 || info.ModelCount != 1)
            {
                throw new InvalidDataException("outer counts changed");
            }
            var (vertices, count, stride) = FindVertexBuffer(info, prm.mesh, patchedPositions, out _, out _);
            if (stride != expectedStride) throw new InvalidDataException("stride changed after write");
            double posError = MaxPositionError(vertices, count, stride, patchedPositions);
            if (posError > 1e-6) throw new InvalidDataException($"patched position round-trip error {posError}");

            // every mesh keeps its official vertex count
            var seen = new HashSet<string>();
            for (int i = 0; i < info.MeshCount; i++)
            {
                var mm = Marshal.PtrToStructure<Mesh>(PtrAt(info.Meshes, i));
                string name = Str(mm.Name);
                int mc = Marshal.ReadInt32(mm.PrimaryVertexData, 4);
                if (!meshCounts.TryGetValue(name, out int expected) || expected != mc)
                {
                    throw new InvalidDataException($"mesh {name} vertex count {mc} != official {meshCounts.GetValueOrDefault(name, -1)}");
                }
                seen.Add(name);
            }
            if (seen.Count != meshCounts.Count) throw new InvalidDataException("mesh set changed");

            IntPtr skel = PtrAt(info.Skeletons, 0);
            int boneCountOut = Marshal.ReadInt32(skel, 4);
            if (boneCountOut != boneCount) throw new InvalidDataException($"bone count changed: {boneCountOut} != {boneCount}");
            IntPtr bones = Marshal.ReadIntPtr(skel, 8);
            foreach (var edit in prm.bone_edits)
            {
                IntPtr addr = IntPtr.Add(bones, edit.index * BoneSize);
                for (int c = 0; c < 3; c++)
                {
                    float value = Marshal.PtrToStructure<float>(IntPtr.Add(addr, BonePositionOffset + c * 4));
                    if (Math.Abs(value - edit.new_local_position[c]) > 1e-6f)
                    {
                        throw new InvalidDataException($"bone {edit.name} rest round-trip failed");
                    }
                }
            }
            foreach (var edit in prm.bone_orientation_edits)
            {
                IntPtr addr = IntPtr.Add(bones, edit.index * BoneSize);
                for (int c = 0; c < 4; c++)
                {
                    float value = Marshal.PtrToStructure<float>(IntPtr.Add(addr, BoneOrientationOffset + c * 4));
                    if (Math.Abs(value - edit.new_local_orientation_xyzw[c]) > 1e-6f)
                    {
                        throw new InvalidDataException($"bone {edit.name} orientation round-trip failed");
                    }
                }
            }
            foreach (var update in prm.inverse_world_updates)
            {
                IntPtr addr = IntPtr.Add(bones, update.index * BoneSize);
                for (int c = 0; c < 16; c++)
                {
                    float value = Marshal.PtrToStructure<float>(IntPtr.Add(addr, BoneInverseWorldOffset + c * 4));
                    if (Math.Abs(value - update.iw_stored[c]) > 1e-5f)
                    {
                        throw new InvalidDataException($"bone {update.name} inverse world round-trip failed");
                    }
                }
            }
        }
        finally
        {
            GrannyFreeFile(file);
        }
    }

    private static int Main(string[] args)
    {
        if (IntPtr.Size != 4 || args.Length != 5)
        {
            Console.Error.WriteLine("usage: official.gr2 params.json patched_positions.bin official_positions.bin output.gr2 (x86)");
            return 2;
        }
        string template = Path.GetFullPath(args[0]);
        var prm = JsonSerializer.Deserialize<Params>(File.ReadAllText(args[1]), new JsonSerializerOptions { IncludeFields = true })!;
        float[] patchedPositions = ReadBin(args[2], prm.vertex_count * 3);
        float[] officialPositions = ReadBin(args[3], prm.vertex_count * 3);
        string output = Path.GetFullPath(args[4]);
        if (File.Exists(output)) throw new IOException($"output exists: {output}");
        Directory.CreateDirectory(Path.GetDirectoryName(output)!);

        IntPtr file = GrannyReadEntireFile(template);
        if (file == IntPtr.Zero) throw new InvalidDataException("GrannyReadEntireFile failed");
        int stride;
        var meshCounts = new Dictionary<string, int>();
        int templateBoneCount;
        try
        {
            IntPtr infoAddr = GrannyGetFileInfo(file);
            var info = Marshal.PtrToStructure<FileInfo>(infoAddr);
            Mesh mesh;
            (IntPtr vertices, int count, stride) = FindVertexBuffer(info, prm.mesh, officialPositions, out _, out mesh);
            for (int i = 0; i < info.MeshCount; i++)
            {
                var mm = Marshal.PtrToStructure<Mesh>(PtrAt(info.Meshes, i));
                meshCounts[Str(mm.Name)] = Marshal.ReadInt32(mm.PrimaryVertexData, 4);
            }
            templateBoneCount = Marshal.ReadInt32(PtrAt(info.Skeletons, 0), 4);
            WritePositions(vertices, count, stride, patchedPositions);
            ApplyBoneEdits(info, prm);
            ApplyObbUpdates(mesh, prm);

            GrannyGetDataTreeFromFile(file, out Variant root);
            IntPtr writer = GrannyBeginFileDataTreeWriting(root.Type, root.Object, 0, 0);
            if (writer == IntPtr.Zero) throw new InvalidOperationException("writer failed");
            bool ok;
            try
            {
                ok = GrannyWriteDataTreeToFile(writer, GrannyGetFileTypeTag(file), GrannyMagic(), output, Sections);
            }
            finally
            {
                GrannyEndFileDataTreeWriting(writer);
            }
            if (!ok || !File.Exists(output)) throw new IOException("write failed");
        }
        finally
        {
            GrannyFreeFile(file);
        }

        VerifyOutput(output, prm, patchedPositions, stride, meshCounts, templateBoneCount);
        var report = new
        {
            template,
            template_sha256 = Sha(template),
            output,
            output_sha256 = Sha(output),
            mesh = prm.mesh,
            vertex_count = prm.vertex_count,
            bone_edits = prm.bone_edits.Count,
            inverse_world_updates = prm.inverse_world_updates.Count,
            obb_updates = prm.obb_updates.Count,
            verified = true,
        };
        File.WriteAllText(output + ".patch.json", JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        Console.WriteLine(JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        return 0;
    }
}
