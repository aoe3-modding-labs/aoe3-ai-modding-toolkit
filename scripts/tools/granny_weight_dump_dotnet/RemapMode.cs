using System.Globalization;
using System.Runtime.InteropServices;
using System.Text.Json;

internal static partial class Program
{
    private const int MaxInfluenceCount = 4;
    private const double PositionToleranceSquared = 1e-6;

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyGetDataTreeFromFile(IntPtr file, out Variant dataTree);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern uint GrannyGetFileTypeTag(IntPtr file);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyBeginFileDataTreeWriting(IntPtr type, IntPtr root, int typeSection, int objectSection);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    [return: MarshalAs(UnmanagedType.I1)]
    private static extern bool GrannyWriteDataTreeToFile(IntPtr writer, uint tag, IntPtr platform, string path, int sections);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyEndFileDataTreeWriting(IntPtr writer);

    private sealed class RemapVertex
    {
        public float[] Position = new float[3];
        public Dictionary<string, int> Weights = new();
    }

    private static IntPtr PlatformMagic()
    {
        IntPtr module = GetModuleHandle(GrannyDll);
        IntPtr address = GetProcAddress(module, "GrannyGRNFileMV_ThisPlatform");
        if (address == IntPtr.Zero) throw new EntryPointNotFoundException("GrannyGRNFileMV_ThisPlatform");
        return Marshal.ReadIntPtr(address);
    }

    private static List<RemapVertex> ReadRemap(string path)
    {
        using var doc = JsonDocument.Parse(File.ReadAllText(path));
        var result = new List<RemapVertex>();
        foreach (var item in doc.RootElement.GetProperty("vertices").EnumerateArray())
        {
            var position = item.GetProperty("position").EnumerateArray().Select(v => v.GetSingle()).ToArray();
            if (position.Length != 3 || position.Any(v => !float.IsFinite(v)))
                throw new InvalidDataException("invalid remap position");
            var vertex = new RemapVertex { Position = position };
            var influences = item.GetProperty("weights").EnumerateObject().ToArray();
            if (influences.Length > MaxInfluenceCount)
                throw new InvalidDataException(
                    $"remap vertex has {influences.Length} influences; maximum is {MaxInfluenceCount}");
            int sum = 0;
            foreach (var pair in influences)
            {
                int weight = pair.Value.GetInt32();
                if (weight <= 0 || weight > 255) throw new InvalidDataException($"invalid weight for {pair.Name}");
                vertex.Weights.Add(pair.Name, weight);
                sum += weight;
            }
            if (sum != 255) throw new InvalidDataException($"weights sum {sum}, expected 255");
            result.Add(vertex);
        }
        if (result.Count == 0) throw new InvalidDataException("empty remap");
        return result;
    }

    private static double PositionDistanceSquared(float[] a, float[] b)
    {
        double distance = 0;
        for (int c = 0; c < 3; c++)
        {
            double delta = a[c] - b[c];
            distance += delta * delta;
        }
        return distance;
    }

    private static int[] BuildRemapPlan(
        List<RemapVertex> expected, float[][] positions, out double maxError, out string mode)
    {
        if (positions.Length == 0) throw new InvalidDataException("cannot remap an empty vertex array");
        bool indexAligned = expected.Count == positions.Length;
        if (indexAligned)
        {
            for (int i = 0; i < positions.Length; i++)
            {
                if (PositionDistanceSquared(positions[i], expected[i].Position) <= PositionToleranceSquared) continue;
                indexAligned = false;
                break;
            }
        }

        mode = indexAligned ? "index" : "unique-position";
        maxError = 0;
        var plan = new int[positions.Length];
        for (int i = 0; i < positions.Length; i++)
        {
            if (indexAligned)
            {
                plan[i] = i;
                maxError = Math.Max(maxError, Math.Sqrt(PositionDistanceSquared(positions[i], expected[i].Position)));
                continue;
            }

            int match = -1;
            double nearest = double.MaxValue;
            for (int j = 0; j < expected.Count; j++)
            {
                double distance = PositionDistanceSquared(positions[i], expected[j].Position);
                nearest = Math.Min(nearest, distance);
                if (distance > PositionToleranceSquared) continue;
                if (match >= 0)
                    throw new InvalidDataException(
                        $"vertex {i} has an ambiguous duplicate position: remap indices {match} and {j} both match");
                match = j;
            }
            if (match < 0)
                throw new InvalidDataException(
                    $"vertex {i} has no matching source position; distance={Math.Sqrt(nearest):G6}");
            plan[i] = match;
            maxError = Math.Max(maxError, Math.Sqrt(PositionDistanceSquared(positions[i], expected[match].Position)));
        }
        return plan;
    }

    private static (IntPtr Vertices, int Stride) FindRawVertices(IntPtr mesh, IntPtr packed, int packedStride, int count)
    {
        IntPtr data = Marshal.ReadIntPtr(mesh, 4);
        if (data == IntPtr.Zero || Marshal.ReadInt32(data, 4) != count)
            throw new InvalidDataException("raw vertex data contract mismatch");
        var matches = new List<(IntPtr, int)>();
        foreach (int offset in new[] { 8, 12, 16, 20 })
        {
            IntPtr vertices = Marshal.ReadIntPtr(data, offset);
            if (vertices == IntPtr.Zero) continue;
            for (int stride = 12; stride <= 96; stride += 4)
            {
                if (!Readable(vertices, (count - 1) * stride + 12)) continue;
                double error = 0;
                for (int i = 0; i < count; i++)
                {
                    IntPtr a = IntPtr.Add(vertices, i * stride);
                    IntPtr b = IntPtr.Add(packed, i * packedStride);
                    for (int c = 0; c < 3; c++)
                        error = Math.Max(error, Math.Abs(Marshal.PtrToStructure<float>(IntPtr.Add(a, c * 4)) - Marshal.PtrToStructure<float>(IntPtr.Add(b, c * 4))));
                }
                if (error < 0.0001) matches.Add((vertices, stride));
            }
        }
        if (matches.Count != 1) throw new InvalidDataException($"cannot identify raw vertex buffer: {matches.Count} matches");
        return matches[0];
    }

    private static int RemapWeights(string sourcePath, string remapPath, string outputPath)
    {
        if (File.Exists(outputPath)) throw new IOException($"output exists: {outputPath}");
        var expected = ReadRemap(remapPath);
        Directory.CreateDirectory(Path.GetDirectoryName(outputPath)!);
        IntPtr file = GrannyReadEntireFile(sourcePath);
        if (file == IntPtr.Zero) throw new InvalidDataException("cannot read source");
        int count = 0;
        double maxError = 0;
        string matchingMode = "";
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            if (info.MeshCount != 1 || info.SkeletonCount != 1)
                throw new InvalidDataException("remap requires one mesh and one skeleton");
            IntPtr skeleton = Marshal.ReadIntPtr(info.Skeletons, 0);
            int boneCount = Marshal.ReadInt32(skeleton, 4);
            IntPtr boneArray = Marshal.ReadIntPtr(skeleton, 8);
            var boneNames = new List<string>();
            for (int i = 0; i < boneCount; i++)
                boneNames.Add(Str(Marshal.ReadIntPtr(IntPtr.Add(boneArray, i * 152))));
            IntPtr mesh = Marshal.ReadIntPtr(info.Meshes, 0);
            int bindingCount = Marshal.ReadInt32(mesh, 28);
            IntPtr bindingIndices = Marshal.ReadIntPtr(mesh, 32);
            var local = new Dictionary<string, int>(StringComparer.Ordinal);
            for (int i = 0; i < bindingCount; i++)
            {
                string bone = Str(Marshal.ReadIntPtr(IntPtr.Add(bindingIndices, i * 36)));
                if (!boneNames.Contains(bone)) throw new InvalidDataException($"binding name not in skeleton: {bone}");
                local.Add(bone, i);
            }
            IntPtr module = GetModuleHandle(GrannyDll);
            IntPtr type = Marshal.ReadIntPtr(GetProcAddress(module, "GrannyPWN343VertexType"));
            var entries = ParseDllVertexType(type);
            var pos = entries.First(e => e.Name == "Position");
            var weight = entries.First(e => e.Name.Contains("BoneWeight", StringComparison.OrdinalIgnoreCase));
            var index = entries.First(e => e.Name.Contains("BoneInd", StringComparison.OrdinalIgnoreCase));
            if (pos.Offset != 0 || weight.Offset != 12 || index.Offset != 16 || weight.Count != 4 || index.Count != 4)
                throw new InvalidDataException("unexpected vertex layout");
            int stride = entries.Max(e => e.Offset + (e.Type == 10 ? 4 : 1) * e.Count);
            count = GrannyGetMeshVertexCount(mesh);
            IntPtr buffer = Marshal.AllocHGlobal(count * stride);
            try
            {
                GrannyCopyMeshVertices(mesh, type, buffer);
                var (rawVertices, rawStride) = FindRawVertices(mesh, buffer, stride, count);
                var actualPositions = new float[count][];
                for (int i = 0; i < count; i++)
                {
                    IntPtr packedVertex = IntPtr.Add(buffer, i * stride);
                    actualPositions[i] = new[]
                    {
                        Marshal.PtrToStructure<float>(packedVertex),
                        Marshal.PtrToStructure<float>(packedVertex + 4),
                        Marshal.PtrToStructure<float>(packedVertex + 8),
                    };
                }
                int[] sourceByVertex = BuildRemapPlan(expected, actualPositions, out maxError, out matchingMode);
                for (int i = 0; i < count; i++)
                {
                    IntPtr vertex = IntPtr.Add(rawVertices, i * rawStride);
                    var weights = expected[sourceByVertex[i]].Weights;
                    if (weights.Count > MaxInfluenceCount)
                        throw new InvalidDataException(
                            $"vertex {i} has {weights.Count} influences; maximum is {MaxInfluenceCount}");
                    for (int k = 0; k < MaxInfluenceCount; k++)
                    {
                        Marshal.WriteByte(vertex, weight.Offset + k, 0);
                        Marshal.WriteByte(vertex, index.Offset + k, 0);
                    }
                    int slot = 0;
                    foreach (var pair in weights)
                    {
                        if (!local.TryGetValue(pair.Key, out int bone))
                            throw new InvalidDataException($"bone {pair.Key} missing from mesh binding table");
                        Marshal.WriteByte(vertex, weight.Offset + slot, (byte)pair.Value);
                        Marshal.WriteByte(vertex, index.Offset + slot, (byte)bone);
                        slot++;
                    }
                }
                GrannyGetDataTreeFromFile(file, out Variant root);
                IntPtr writer = GrannyBeginFileDataTreeWriting(root.Type, root.Object, 0, 0);
                if (writer == IntPtr.Zero) throw new InvalidDataException("writer failed");
                try
                {
                    if (!GrannyWriteDataTreeToFile(writer, GrannyGetFileTypeTag(file), PlatformMagic(), outputPath, 8))
                        throw new IOException("write failed");
                }
                finally
                {
                    GrannyEndFileDataTreeWriting(writer);
                }
            }
            finally
            {
                Marshal.FreeHGlobal(buffer);
            }
        }
        finally
        {
            GrannyFreeFile(file);
        }
        Console.WriteLine(JsonSerializer.Serialize(new { passed = true, vertices = count, matching_mode = matchingMode, max_position_error = maxError, output = outputPath }));
        return 0;
    }
}
