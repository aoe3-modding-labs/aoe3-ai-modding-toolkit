using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;

// Rewrites a Granny mesh's TextureCoordinates0 UV pairs in place via the
// Granny SDK data-tree writer (positions, normals, tangents, topology,
// weights all untouched).  The vertex buffer and stride are discovered by
// matching official_positions.bin, then the UV component offset is discovered
// by matching official_uv.bin; uv_writes in params.json carries the new
// (u,v) pairs, full-mesh or any subset, so a block can be re-mapped to the
// stone window without touching its geometry or the surrounding wall.
internal static class Program
{
    private const string GrannyDll = "granny2.dll";
    private const int Sections = 8;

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
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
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

    internal sealed class Params
    {
        public required string mesh;
        public required int vertex_count;
        public required List<UvWrite> uv_writes;
    }

    internal sealed class UvWrite
    {
        public required int index;
        public required float[] uv;
    }

    internal static void ValidateParams(Params prm)
    {
        if (string.IsNullOrWhiteSpace(prm.mesh)) throw new InvalidDataException("mesh must be a non-empty name");
        if (prm.vertex_count <= 0) throw new InvalidDataException($"vertex_count must be positive: {prm.vertex_count}");
        if (prm.uv_writes == null || prm.uv_writes.Count == 0)
            throw new InvalidDataException("uv_writes must contain at least one entry");
        var seen = new HashSet<int>();
        foreach (var write in prm.uv_writes)
        {
            if (write == null) throw new InvalidDataException("uv_writes contains a null entry");
            if (write.uv == null || write.uv.Length != 2 || !float.IsFinite(write.uv[0]) || !float.IsFinite(write.uv[1]))
                throw new InvalidDataException($"uv_writes[{write.index}] must carry two finite floats");
            if (write.index < 0 || write.index >= prm.vertex_count)
                throw new InvalidDataException($"uv write index out of range: {write.index} (vertex_count={prm.vertex_count})");
            if (!seen.Add(write.index)) throw new InvalidDataException($"duplicate uv write index: {write.index}");
        }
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

    private static double MaxComponentError(IntPtr vertices, int count, int stride, int offset, int comps, float[] reference)
    {
        double error = 0;
        for (int i = 0; i < count; i++)
        {
            IntPtr addr = IntPtr.Add(vertices, i * stride + offset);
            if (IsBadReadPtr(addr, (UIntPtr)(uint)(comps * 4))) return double.MaxValue;
            for (int c = 0; c < comps; c++)
            {
                float value = Marshal.PtrToStructure<float>(IntPtr.Add(addr, c * 4));
                error = Math.Max(error, Math.Abs(value - reference[i * comps + c]));
            }
        }
        return error;
    }

    private static (IntPtr vertices, int count, int stride) FindVertexBuffer(
        FileInfo info, string meshName, float[] officialPositions)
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
                    if (MaxComponentError(vertices, count, stride, 0, 3, officialPositions) < 1e-4)
                    {
                        matches.Add((offset, stride));
                    }
                }
            }
            if (matches.Count != 1)
            {
                throw new InvalidDataException($"vertex buffer discovery failed: candidates=[{string.Join(";", matches)}]");
            }
            IntPtr found = Marshal.ReadIntPtr(vd, matches[0].offset);
            Console.Error.WriteLine($"vertex buffer: offset={matches[0].offset} stride={matches[0].stride} count={count}");
            return (found, count, matches[0].stride);
        }
        throw new InvalidDataException($"mesh not found: {meshName}");
    }

    private static int FindUvOffset(IntPtr vertices, int count, int stride, float[] officialUvs)
    {
        var matches = new List<int>();
        for (int offset = 8; offset <= stride - 8; offset += 4)
        {
            if (MaxComponentError(vertices, count, stride, offset, 2, officialUvs) < 1e-3)
            {
                matches.Add(offset);
            }
        }
        if (matches.Count != 1)
        {
            throw new InvalidDataException($"uv offset discovery failed: candidates=[{string.Join(";", matches)}]");
        }
        Console.Error.WriteLine($"uv offset: {matches[0]}");
        return matches[0];
    }

    private static void WriteUvs(IntPtr vertices, int stride, int uvOffset, List<UvWrite> writes)
    {
        foreach (var write in writes)
        {
            IntPtr addr = IntPtr.Add(vertices, write.index * stride + uvOffset);
            Marshal.StructureToPtr(write.uv[0], addr, false);
            Marshal.StructureToPtr(write.uv[1], IntPtr.Add(addr, 4), false);
        }
    }

    private static void VerifyOutput(string output, Params prm, float[] officialPositions, int uvOffset)
    {
        IntPtr file = GrannyReadEntireFile(output);
        if (file == IntPtr.Zero) throw new InvalidDataException("re-read failed");
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            var (vertices, count, stride) = FindVertexBuffer(info, prm.mesh, officialPositions);
            foreach (var write in prm.uv_writes)
            {
                IntPtr addr = IntPtr.Add(vertices, write.index * stride + uvOffset);
                for (int c = 0; c < 2; c++)
                {
                    float value = Marshal.PtrToStructure<float>(IntPtr.Add(addr, c * 4));
                    if (Math.Abs(value - write.uv[c]) > 1e-6f)
                    {
                        throw new InvalidDataException($"uv round-trip failed at vertex {write.index}");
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
        if (IntPtr.Size != 4)
        {
            Console.Error.WriteLine("ERROR: run as x86; the compatible Granny runtime is 32-bit.");
            return 2;
        }
        if (args.Length != 5)
        {
            Console.Error.WriteLine("usage: official.gr2 params.json official_positions.bin official_uv.bin output.gr2 (x86)");
            return 1;
        }
        string template = Path.GetFullPath(args[0]);
        string paramsPath = Path.GetFullPath(args[1]);
        string positionsPath = Path.GetFullPath(args[2]);
        string uvsPath = Path.GetFullPath(args[3]);
        string output = Path.GetFullPath(args[4]);
        foreach (string path in new[] { template, paramsPath, positionsPath, uvsPath })
        {
            if (!File.Exists(path))
            {
                Console.Error.WriteLine($"ERROR: input not found: {path}");
                return 3;
            }
        }
        if (File.Exists(output))
        {
            Console.Error.WriteLine($"ERROR: output exists: {output}");
            return 3;
        }
        Params prm;
        try
        {
            prm = JsonSerializer.Deserialize<Params>(File.ReadAllText(paramsPath), new JsonSerializerOptions { IncludeFields = true })
                ?? throw new InvalidDataException("params.json is empty");
            ValidateParams(prm);
        }
        catch (Exception error) when (error is JsonException or IOException or InvalidDataException)
        {
            Console.Error.WriteLine($"ERROR: invalid params.json: {error.Message}");
            return 3;
        }
        float[] officialPositions;
        float[] officialUvs;
        try
        {
            officialPositions = ReadBin(positionsPath, prm.vertex_count * 3);
            officialUvs = ReadBin(uvsPath, prm.vertex_count * 2);
        }
        catch (Exception error) when (error is IOException or InvalidDataException)
        {
            Console.Error.WriteLine($"ERROR: {error.Message}");
            return 3;
        }
        Directory.CreateDirectory(Path.GetDirectoryName(output)!);

        IntPtr file = GrannyReadEntireFile(template);
        if (file == IntPtr.Zero) throw new InvalidDataException("GrannyReadEntireFile failed");
        int uvOffset;
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            var (vertices, count, stride) = FindVertexBuffer(info, prm.mesh, officialPositions);
            uvOffset = FindUvOffset(vertices, count, stride, officialUvs);
            WriteUvs(vertices, stride, uvOffset, prm.uv_writes);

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

        VerifyOutput(output, prm, officialPositions, uvOffset);
        var report = new
        {
            template,
            template_sha256 = Sha(template),
            output,
            output_sha256 = Sha(output),
            mesh = prm.mesh,
            vertex_count = prm.vertex_count,
            uv_writes = prm.uv_writes.Count,
            verified = true,
        };
        File.WriteAllText(output + ".patch.json", JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        Console.WriteLine(JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        return 0;
    }
}
