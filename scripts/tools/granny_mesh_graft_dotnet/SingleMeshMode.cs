using System.Globalization;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;

// `--single` mode of granny_mesh_graft_dotnet: replace ONE named mesh of a
// multi-mesh host with a single-mesh donor, keeping the host's file, skeleton,
// materials, mesh name and material binding.
//
// Why a separate mode: the other two modes require template and donor to carry the
// same mesh count (--skinned maps *every* template mesh, the rigid default matches
// meshes by name). Single mode handles a multi-mesh host with a one-mesh donor,
// with an optional per-file transform when the inputs use different placements.
//
//   granny_mesh_graft_dotnet host.gr2 donor.gr2 out.gr2 --single HOST_MESH DONOR_MESH [x,y,z REFERENCE.bin]
//
// The reference bin is the donor's bind-pose positions (float32 xyz triples, as
// produced by `gr2_obj_io.py --verts-bin`); it is what lets the position buffer be
// identified by *matching* rather than by guessing a stride.
internal static partial class Program
{
    private const int SingleMinArgs = 6;

    private static bool IsSingleMode(string[] args) =>
        args.Length >= SingleMinArgs && args[3] == "--single";

    private static int RunSingle(string[] args)
    {
        string hostPath = Path.GetFullPath(args[0]);
        string donorPath = Path.GetFullPath(args[1]);
        string output = Path.GetFullPath(args[2]);
        string hostMeshName = args[4];
        string donorMeshName = args[5];
        float[] offset = Array.Empty<float>();
        float[] donorReference = Array.Empty<float>();
        float[] rotation = Array.Empty<float>();
        if (args.Length >= 2 && args[^2] == "--rot")
        {
            rotation = args[^1].Split(',').Select(v => float.Parse(v, CultureInfo.InvariantCulture)).ToArray();
            if (rotation.Length != 9) throw new InvalidDataException("--rot needs 9 row-major values (row-vector convention)");
            args = args[..^2];
        }
        float scale = 1f;
        if (args.Length >= 1 && args[^1].StartsWith("--scale=", StringComparison.Ordinal))
        {
            scale = float.Parse(args[^1].Substring("--scale=".Length), CultureInfo.InvariantCulture);
            args = args[..^1];
        }
        if (args.Length >= 2 && args[^2] == "--scale")
        {
            scale = float.Parse(args[^1], CultureInfo.InvariantCulture);
            if (!float.IsFinite(scale) || scale <= 0f) throw new InvalidDataException("--scale must be finite and positive");
            args = args[..^2];
        }
        if (args.Length == 7 || args.Length == 8)
        {
            if (args.Length == 8)
                offset = args[6].Split(',').Select(v => float.Parse(v, CultureInfo.InvariantCulture)).ToArray();
            byte[] refBytes = File.ReadAllBytes(args[^1]);
            donorReference = new float[refBytes.Length / 4];
            Buffer.BlockCopy(refBytes, 0, donorReference, 0, refBytes.Length);
        }
        else if (args.Length != SingleMinArgs)
        {
            Console.Error.WriteLine(SingleUsage);
            return 2;
        }
        if (offset.Length != 0 && offset.Length != 3)
            throw new InvalidDataException("offset must be x,y,z");
        if (offset.Length == 3 && donorReference.Length == 0)
            throw new InvalidDataException("an offset needs the donor reference positions bin");
        if (File.Exists(output)) throw new IOException($"output exists: {output}");
        Directory.CreateDirectory(Path.GetDirectoryName(output)!);

        IntPtr hostFile = GrannyReadEntireFile(hostPath);
        IntPtr donorFile = GrannyReadEntireFile(donorPath);
        if (hostFile == IntPtr.Zero || donorFile == IntPtr.Zero) throw new InvalidDataException("read failed");
        Dictionary<string, int> countsBefore;
        int donorStride;
        int donorVertexCount;
        List<string> graftedBindings;
        byte[]? expectedDirections = null;
        try
        {
            var hi = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(hostFile));
            var di = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(donorFile));
            countsBefore = SingleMeshCounts(hi);
            var hostBones = SingleSkeletonBones(hi);

            var (donorMesh, _) = SingleFindMesh(di, donorMeshName);
            int donorCount = Marshal.ReadInt32(donorMesh.PrimaryVertexData, 4);
            if (donorReference.Length != 0 && donorCount != donorReference.Length / 3)
                throw new InvalidDataException($"donor vertex count {donorCount} != reference {donorReference.Length / 3}");

            var bindings = SingleBindingNames(donorMesh.BoneBindings, donorMesh.BoneBindingCount);
            var missing = bindings.Where(n => !hostBones.Contains(n)).ToList();
            if (missing.Count > 0)
                throw new InvalidDataException($"donor binds bones absent from host skeleton: {string.Join(",", missing)}");
            if (donorMesh.MaterialBindingCount != 1)
                throw new InvalidDataException(
                    $"donor mesh {donorMeshName} has {donorMesh.MaterialBindingCount} material bindings; " +
                    "the host keeps its own single binding, so a multi-material donor needs an explicit decision");

            IntPtr donorVerts = donorReference.Length != 0
                ? SingleFindVertexBuffer(di, donorMeshName, donorReference, out donorStride).Vertices
                : SingleFindVertexBufferByStride(donorMesh, out donorStride);

            if (offset.Length == 3 || rotation.Length == 9 || scale != 1f)
            {
                bool rotate = rotation.Length == 9;
                if (rotate && donorStride < 24)
                    throw new InvalidDataException(
                        $"rotation needs the packed normal/tangent at +12/+16; donor stride is {donorStride}");
                if (rotate) expectedDirections = new byte[donorCount * 8];
                for (int i = 0; i < donorCount; i++)
                {
                    IntPtr addr = IntPtr.Add(donorVerts, i * donorStride);
                    var p = new float[3];
                    for (int c = 0; c < 3; c++) p[c] = Marshal.PtrToStructure<float>(IntPtr.Add(addr, c * 4));
                    if (rotate) p = SingleRotate(p, rotation);
                    for (int c = 0; c < 3; c++)
                        Marshal.StructureToPtr(p[c] * scale + (offset.Length == 3 ? offset[c] : 0f), IntPtr.Add(addr, c * 4), false);
                    if (!rotate) continue;
                    int normalOffset = donorStride >= 52 && SingleIsFloatDirection(IntPtr.Add(addr, 20)) ? 20
                        : donorStride >= 52 && SingleIsFloatDirection(IntPtr.Add(addr, 16)) ? 16 : 12;
                    bool floatDirections = donorStride >= normalOffset + 12 && SingleIsFloatDirection(IntPtr.Add(addr, normalOffset));
                    for (int comp = 0; comp < 2; comp++)
                    {
                        IntPtr dirAddr = IntPtr.Add(addr, 12 + comp * 4);
                        if (floatDirections)
                        {
                            if (comp == 1 && (donorStride < normalOffset + 24 || !SingleIsFloatVector(IntPtr.Add(addr, normalOffset + 12))))
                                continue;
                            int offsetFloats = normalOffset + comp * 12;
                            IntPtr floatAddr = IntPtr.Add(addr, offsetFloats);
                            var d = SingleReadFloat3(floatAddr);
                            d = SingleRotate(d, rotation);
                            for (int c = 0; c < 3; c++)
                                Marshal.StructureToPtr(d[c], IntPtr.Add(floatAddr, c * 4), false);
                            for (int k = 0; k < 4; k++)
                                expectedDirections![i * 8 + comp * 4 + k] = Marshal.ReadByte(floatAddr, k);
                            continue;
                        }
                        float[] packed = SingleUnpackSnorm8(dirAddr);
                        double len = Math.Sqrt(packed[0] * packed[0] + packed[1] * packed[1] + packed[2] * packed[2]);
                        if (Math.Abs(len - 1) > 0.08)
                            throw new InvalidDataException(
                                $"vertex {i} component @+{12 + comp * 4} is not a unit snorm8 direction (len {len:F3}); " +
                                "refusing to rotate an unrecognised vertex layout");
                        SinglePackSnorm8(dirAddr, SingleRotate(packed, rotation));
                        for (int k = 0; k < 4; k++)
                            expectedDirections![i * 8 + comp * 4 + k] = Marshal.ReadByte(dirAddr, k);
                    }
                }
                donorReference = SingleTransform(donorReference, rotation, offset, scale);
            }

            var (hostMesh, hostMeshAddr) = SingleFindMesh(hi, hostMeshName);
            IntPtr oldVd = hostMesh.PrimaryVertexData;
            IntPtr oldTopo = hostMesh.PrimaryTopology;

            hostMesh.PrimaryVertexData = donorMesh.PrimaryVertexData;
            hostMesh.MorphTargetCount = donorMesh.MorphTargetCount;
            hostMesh.MorphTargets = donorMesh.MorphTargets;
            hostMesh.PrimaryTopology = donorMesh.PrimaryTopology;
            hostMesh.BoneBindingCount = donorMesh.BoneBindingCount;
            hostMesh.BoneBindings = donorMesh.BoneBindings;
            Marshal.StructureToPtr(hostMesh, hostMeshAddr, false);

            // keep the file-level registries consistent: the slots that held the old
            // host geometry now hold the donor's
            int vdSlot = SingleSlotHolding(hi.VertexDatas, hi.VertexDataCount, oldVd);
            if (vdSlot < 0) throw new InvalidDataException("old host vertex data not in file array");
            Marshal.WriteIntPtr(hi.VertexDatas, vdSlot * IntPtr.Size, donorMesh.PrimaryVertexData);
            int topoSlot = SingleSlotHolding(hi.TriTopologies, hi.TriTopologyCount, oldTopo);
            if (topoSlot < 0) throw new InvalidDataException("old host topology not in file array");
            Marshal.WriteIntPtr(hi.TriTopologies, topoSlot * IntPtr.Size, donorMesh.PrimaryTopology);
            GC.KeepAlive(hi);

            GrannyGetDataTreeFromFile(hostFile, out Variant root);
            IntPtr writer = GrannyBeginFileDataTreeWriting(root.Type, root.Object, 0, 0);
            if (writer == IntPtr.Zero) throw new InvalidOperationException("writer failed");
            bool ok;
            try
            {
                ok = GrannyWriteDataTreeToFile(writer, GrannyGetFileTypeTag(hostFile),
                    GetThisPlatformMagicValue(), output, GrannyStandardSectionCount);
            }
            finally
            {
                GrannyEndFileDataTreeWriting(writer);
            }
            if (!ok || !File.Exists(output)) throw new IOException("write failed");
            graftedBindings = bindings;
            donorVertexCount = donorCount;
        }
        finally
        {
            GrannyFreeFile(hostFile);
            GrannyFreeFile(donorFile);
        }

        // verify by reading the result back
        IntPtr check = GrannyReadEntireFile(output);
        if (check == IntPtr.Zero) throw new InvalidDataException("reread failed");
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(check));
            var after = SingleMeshCounts(info);
            if (after.Count != countsBefore.Count) throw new InvalidDataException("mesh set changed");
            foreach (var (name, before) in countsBefore)
            {
                int expect = name == hostMeshName ? donorVertexCount : before;
                if (after[name] != expect)
                    throw new InvalidDataException($"mesh {name} vertex count {after[name]} != expected {expect}");
            }
            var (mesh, _) = SingleFindMesh(info, hostMeshName);
            var names = SingleBindingNames(mesh.BoneBindings, mesh.BoneBindingCount);
            if (!names.SequenceEqual(graftedBindings))
                throw new InvalidDataException($"grafted bindings changed: {string.Join(",", names)}");
            if (donorReference.Length != 0)
            {
                var found = SingleFindVertexBuffer(info, hostMeshName, donorReference, out _);
                double err = SinglePositionError(found.Vertices, found.Count, found.Stride, donorReference);
                if (err > 1e-5) throw new InvalidDataException($"grafted position round-trip error {err}");
                if (expectedDirections != null)
                {
                    for (int i = 0; i < donorVertexCount; i++)
                    {
                        IntPtr vertex = IntPtr.Add(found.Vertices, i * found.Stride);
                        int normalOffset = found.Stride >= 52 && SingleIsFloatDirection(IntPtr.Add(vertex, 20)) ? 20
                            : found.Stride >= 52 && SingleIsFloatDirection(IntPtr.Add(vertex, 16)) ? 16 : 12;
                        for (int component = 0; component < 2; component++)
                        {
                            int directionOffset = normalOffset + component * 12;
                            if (component == 1 && found.Stride >= normalOffset + 24 &&
                                !SingleIsFloatVector(IntPtr.Add(vertex, normalOffset + 12)))
                                continue;
                            for (int k = 0; k < 4; k++)
                            {
                                byte got = Marshal.ReadByte(IntPtr.Add(vertex, directionOffset + k));
                                if (got != expectedDirections[i * 8 + component * 4 + k])
                                    throw new InvalidDataException($"direction round-trip mismatch at vertex {i} byte +{directionOffset + k}");
                            }
                        }
                    }
                }
            }
        }
        finally
        {
            GrannyFreeFile(check);
        }

        var report = new
        {
            mode = "single",
            host = hostPath,
            host_sha256 = Sha256(hostPath),
            donor = donorPath,
            donor_sha256 = Sha256(donorPath),
            output,
            output_sha256 = Sha256(output),
            host_mesh = hostMeshName,
            host_mesh_vertices_before = countsBefore[hostMeshName],
            donor_mesh = donorMeshName,
            grafted_vertex_count = donorVertexCount,
            donor_stride = donorStride,
            offset = offset.Length == 3 ? offset : new float[] { 0, 0, 0 },
            rotation_row_vector = rotation.Length == 9 ? rotation : new float[9],
            grafted_bone_bindings = graftedBindings,
            other_mesh_counts_kept = countsBefore.Where(kv => kv.Key != hostMeshName)
                                                  .ToDictionary(kv => kv.Key, kv => kv.Value),
            verified = true,
        };
        File.WriteAllText(output + ".graft.json", JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        Console.WriteLine(JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        return 0;
    }

    private const string SingleUsage =
        "usage: granny_mesh_graft_dotnet host.gr2 donor.gr2 out.gr2 --single HOST_MESH DONOR_MESH [x,y,z donor_positions.bin] [--rot r00,...,r22]";

    private readonly record struct SingleVb(IntPtr Vertices, int Count, int Stride);

    private static (Mesh mesh, IntPtr addr) SingleFindMesh(FileInfo info, string name)
    {
        for (int i = 0; i < info.MeshCount; i++)
        {
            IntPtr addr = PtrAt(info.Meshes, i);
            var m = Marshal.PtrToStructure<Mesh>(addr);
            if (Str(m.Name) == name) return (m, addr);
        }
        throw new InvalidDataException($"mesh not found: {name}");
    }

    private static Dictionary<string, int> SingleMeshCounts(FileInfo info)
    {
        var outp = new Dictionary<string, int>();
        for (int i = 0; i < info.MeshCount; i++)
        {
            var m = Marshal.PtrToStructure<Mesh>(PtrAt(info.Meshes, i));
            outp[Str(m.Name)] = Marshal.ReadInt32(m.PrimaryVertexData, 4);
        }
        return outp;
    }

    private static HashSet<string> SingleSkeletonBones(FileInfo info)
    {
        var names = new HashSet<string>(StringComparer.Ordinal);
        for (int s = 0; s < info.SkeletonCount; s++)
        {
            var skel = Marshal.PtrToStructure<Skeleton>(PtrAt(info.Skeletons, s));
            for (int b = 0; b < skel.BoneCount; b++)
            {
                var bone = Marshal.PtrToStructure<Bone>(IntPtr.Add(skel.Bones, b * Marshal.SizeOf<Bone>()));
                names.Add(Str(bone.Name));
            }
        }
        return names;
    }

    private static List<string> SingleBindingNames(IntPtr bindings, int count)
    {
        var names = new List<string>();
        for (int i = 0; i < count; i++)
            names.Add(Str(Marshal.ReadIntPtr(IntPtr.Add(bindings, i * Marshal.SizeOf<BoneBinding>()))));
        return names;
    }

    private static double SinglePositionError(IntPtr vertices, int count, int stride, float[] reference)
    {
        double error = 0;
        for (int i = 0; i < count; i++)
        {
            IntPtr addr = IntPtr.Add(vertices, i * stride);
            if (IsBadReadPtrSafe(addr, 12)) return double.MaxValue;
            for (int c = 0; c < 3; c++)
                error = Math.Max(error, Math.Abs(Marshal.PtrToStructure<float>(IntPtr.Add(addr, c * 4)) - reference[i * 3 + c]));
        }
        return error;
    }

    [DllImport("kernel32.dll")]
    private static extern bool IsBadReadPtr(IntPtr ptr, UIntPtr size);

    private static bool IsBadReadPtrSafe(IntPtr ptr, int size) => IsBadReadPtr(ptr, (UIntPtr)size);

    // the position triple is always the first component, but the vertex-data layout
    // differs between GR2 generations, so exactly one (offset, stride) may match
    private static SingleVb SingleFindVertexBuffer(FileInfo info, string meshName, float[] reference, out int strideOut)
    {
        var (mesh, _) = SingleFindMesh(info, meshName);
        IntPtr vd = mesh.PrimaryVertexData;
        int count = Marshal.ReadInt32(vd, 4);
        if (count != reference.Length / 3)
            throw new InvalidDataException($"vertex count mismatch on {meshName}: file={count} reference={reference.Length / 3}");
        var matches = new List<(int offset, int stride)>();
        foreach (int candidateOffset in new[] { 8, 12, 16, 20 })
        {
            IntPtr vertices = Marshal.ReadIntPtr(vd, candidateOffset);
            if (vertices == IntPtr.Zero || vertices.ToInt32() < 0x10000) continue;
            for (int stride = 12; stride <= 96; stride += 4)
            {
                if (IsBadReadPtrSafe(vertices, 12)) continue;
                IntPtr last = IntPtr.Add(vertices, (count - 1) * stride + 8);
                if (IsBadReadPtrSafe(last, 4)) continue;
                if (SinglePositionError(vertices, count, stride, reference) < 1e-4) matches.Add((candidateOffset, stride));
            }
        }
        if (matches.Count != 1)
            throw new InvalidDataException($"vertex buffer discovery failed on {meshName}: candidates=[{string.Join(";", matches)}]");
        strideOut = matches[0].stride;
        return new SingleVb(Marshal.ReadIntPtr(vd, matches[0].offset), count, matches[0].stride);
    }

    private static IntPtr SingleFindVertexBufferByStride(Mesh mesh, out int strideOut)
    {
        // no reference buffer: take the layout the SDK reports for this vertex data
        IntPtr vd = mesh.PrimaryVertexData;
        int count = Marshal.ReadInt32(vd, 4);
        foreach (int candidateOffset in new[] { 8, 12, 16, 20 })
        {
            IntPtr vertices = Marshal.ReadIntPtr(vd, candidateOffset);
            if (vertices == IntPtr.Zero || vertices.ToInt32() < 0x10000) continue;
            foreach (int stride in new[] { 12, 20, 24, 28, 32, 36, 40, 44, 48, 56, 64 })
            {
                IntPtr last = IntPtr.Add(vertices, (count - 1) * stride + 8);
                if (IsBadReadPtrSafe(last, 4)) continue;
                strideOut = stride;
                return vertices;
            }
        }
        strideOut = 0;
        throw new InvalidDataException("cannot locate the donor position buffer without a reference bin");
    }

    private static int SingleSlotHolding(IntPtr array, int count, IntPtr value)
    {
        for (int i = 0; i < count; i++)
            if (PtrAt(array, i) == value) return i;
        return -1;
    }

    private static float[] SingleTranslate(float[] source, float[] offset)
    {
        var result = new float[source.Length];
        Array.Copy(source, result, source.Length);
        for (int i = 0; i < result.Length / 3; i++)
            for (int c = 0; c < 3; c++)
                result[i * 3 + c] += offset[c];
        return result;
    }

    // Row-vector convention, matching the GR2 matrices: p' = p * R with R row-major.
    private static float[] SingleRotate(float[] v, float[] r) =>
        new[]
        {
            v[0] * r[0] + v[1] * r[3] + v[2] * r[6],
            v[0] * r[1] + v[1] * r[4] + v[2] * r[7],
            v[0] * r[2] + v[1] * r[5] + v[2] * r[8],
        };

    private static float[] SingleReadFloat3(IntPtr addr)
    {
        var result = new float[3];
        for (int c = 0; c < 3; c++) result[c] = Marshal.PtrToStructure<float>(IntPtr.Add(addr, c * 4));
        return result;
    }

    private static bool SingleIsFloatDirection(IntPtr addr)
    {
        var d = SingleReadFloat3(addr);
        double len = Math.Sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
        return len > 0.92 && len < 1.08;
    }

    private static bool SingleIsFloatVector(IntPtr addr)
    {
        var d = SingleReadFloat3(addr);
        double len = Math.Sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
        return double.IsFinite(len) && len < 5.0;
    }

    private static float[] SingleUnpackSnorm8(IntPtr addr)
    {
        var d = new float[3];
        for (int c = 0; c < 3; c++) d[c] = (sbyte)Marshal.ReadByte(addr, c) / 127f;
        return d;
    }

    private static void SinglePackSnorm8(IntPtr addr, float[] d)
    {
        for (int c = 0; c < 3; c++)
            Marshal.WriteByte(addr, c, (byte)(sbyte)(int)Math.Round(Math.Clamp(d[c], -1f, 1f) * 127f));
    }

    private static float[] SingleTransform(float[] source, float[] rotation, float[] offset, float scale = 1f)
    {
        var result = new float[source.Length];
        for (int i = 0; i < source.Length / 3; i++)
        {
            var p = new[] { source[i * 3], source[i * 3 + 1], source[i * 3 + 2] };
            if (rotation.Length == 9) p = SingleRotate(p, rotation);
            for (int c = 0; c < 3; c++) result[i * 3 + c] = p[c] * scale + (offset.Length == 3 ? offset[c] : 0f);
        }
        return result;
    }
}
