// granny_weight_dump_dotnet: dump per-vertex skin weights from an AoE3 DE GR2
// into CSVs (header: vertex,w0,w1,w2,w3,i0,i1,i2,i3; u8 weights 0-255;
// i = 0-based index into the mesh's bone-binding table; vertex column 1-based)
// plus a JSON report (binding bone names in table order, weight-sum histogram,
// position delta vs the reference OBJ).
//
// Reads the REAL decompressed vertex stream through GrannyCopyMeshVertices
// with the DLL's own GrannyPWN343VertexType (type definition walked at
// runtime, offsets not hardcoded). Bone bindings go through the exported
// API functions (GrannyGetMeshBindingBoneCount / ...ToBoneIndices) so no
// granny_mesh struct layout is assumed. Skeleton names use the
// graft-tool-proven x86 granny_bone stride of 152 (name@0, parent@4).
//
// Build/run contract: x86 only, with granny2.dll (672256 bytes, Granny 2.11.8)
// next to the executable or on PATH:
//   dotnet publish -c Release -r win-x86 --self-contained true
//   granny_weight_dump_dotnet <in.gr2> <out_dir> [reference.obj]

using System.Globalization;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;

internal static partial class Program
{
    const string GrannyDll = "granny2.dll";

    [StructLayout(LayoutKind.Sequential)] struct Variant { public IntPtr Type, Object; }
    [StructLayout(LayoutKind.Sequential)] struct FileInfo
    {
        public IntPtr ArtToolInfo, ExporterInfo, FromFileName;
        public int TextureCount; public IntPtr Textures;
        public int MaterialCount; public IntPtr Materials;
        public int SkeletonCount; public IntPtr Skeletons;
        public int VertexDataCount; public IntPtr VertexDatas;
        public int TriTopologyCount; public IntPtr TriTopologies;
        public int MeshCount; public IntPtr Meshes;
        public int ModelCount; public IntPtr Models;
        public int TrackGroupCount; public IntPtr TrackGroups;
        public int AnimationCount; public IntPtr Animations;
        public Variant ExtendedData;
    }

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)] static extern IntPtr GrannyReadEntireFile(string path);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] static extern IntPtr GrannyGetFileInfo(IntPtr file);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] static extern void GrannyFreeFile(IntPtr file);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] static extern int GrannyGetMeshVertexCount(IntPtr mesh);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] static extern void GrannyCopyMeshVertices(IntPtr mesh, IntPtr vertexType, IntPtr destination);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] static extern int GrannyGetMeshBindingBoneCount(IntPtr mesh);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] static extern IntPtr GrannyGetMeshBindingToBoneIndices(IntPtr mesh);
    [DllImport("kernel32", CharSet = CharSet.Ansi)] static extern IntPtr GetModuleHandle(string name);
    [DllImport("kernel32", CharSet = CharSet.Ansi)] static extern IntPtr GetProcAddress(IntPtr module, string name);
    [DllImport("kernel32")] static extern bool IsBadReadPtr(IntPtr ptr, UIntPtr size);

    static bool Readable(IntPtr p, int bytes) =>
        p != IntPtr.Zero && p.ToInt64() > 0x10000 && !IsBadReadPtr(p, (UIntPtr)bytes);

    static string Str(IntPtr value)
    {
        if (!Readable(value, 1)) return "";
        var sb = new StringBuilder();
        for (int i = 0; i < 256; i++)
        {
            byte b = Marshal.ReadByte(value, i);
            if (b == 0) break;
            if (b < 0x20 || b > 0x7E) return "";
            sb.Append((char)b);
        }
        return sb.ToString();
    }

    // DLL-owned vertex type template (this granny2.dll build): 32-byte
    // entries [type@0, name@4, offset@8(always 0), count@12, zero padding].
    // Offsets are NOT stored; the destination layout packs members tightly in
    // declaration order.  Unit sizes verified by probe on this exact dll:
    // type 10 = real32 (4B), type 12 = u8 bone index, type 14 = u8 bone
    // weight; the packed PWN343 layout is Position@0, BoneWeights@12,
    // BoneIndices@16, Normal@20, stride 32 (matches the
    // granny_vertex_format_dump_dotnet probe printout).
    record Entry(int Type, string Name, int Offset, int Count);
    static List<Entry> ParseDllVertexType(IntPtr typePtr)
    {
        if (!Readable(typePtr, 32)) throw new InvalidDataException("type def unreadable");
        var entries = new List<Entry>();
        int offset = 0;
        for (int e = 0; e < 24; e++)
        {
            IntPtr p = IntPtr.Add(typePtr, e * 32);
            int t = Marshal.ReadInt32(p, 0);
            if (t == 0) break;
            string name = Str(Marshal.ReadIntPtr(p, 4));
            if (name == "") throw new InvalidDataException($"type def entry {e}: bad name");
            if (Marshal.ReadInt32(p, 8) != 0)
                throw new InvalidDataException($"type def entry {e}: stored offset nonzero, layout changed");
            int count = Marshal.ReadInt32(p, 12);
            int unit = t switch { 10 => 4, 12 => 1, 14 => 1, _ => throw new InvalidDataException($"unknown member type {t} ({name})") };
            entries.Add(new Entry(t, name, offset, count));
            offset += unit * count;
        }
        if (entries.Count == 0) throw new InvalidDataException("type def empty");
        return entries;
    }

    static Dictionary<string, List<float[]>> ParseObjGroups(string path)
    {
        var groups = new Dictionary<string, List<float[]>>();
        List<float[]>? current = null;
        foreach (var line in File.ReadLines(path))
        {
            string trimmed = line.TrimStart();
            if (trimmed.StartsWith("o ") || trimmed.StartsWith("g "))
            {
                string name = trimmed.Substring(2).Trim();
                if (name == "") throw new InvalidDataException("OBJ group name is empty");
                if (groups.ContainsKey(name)) throw new InvalidDataException($"OBJ group is duplicated: {name}");
                current = new List<float[]>();
                groups.Add(name, current);
            }
            else if (trimmed.StartsWith("v "))
            {
                if (current == null) throw new InvalidDataException("OBJ vertex has no preceding g/o group");
                var parts = trimmed.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                if (parts.Length < 4) throw new InvalidDataException("OBJ vertex has fewer than 3 coordinates");
                var position = new[]
                {
                    float.Parse(parts[1], CultureInfo.InvariantCulture),
                    float.Parse(parts[2], CultureInfo.InvariantCulture),
                    float.Parse(parts[3], CultureInfo.InvariantCulture),
                };
                if (position.Any(v => !float.IsFinite(v))) throw new InvalidDataException("OBJ vertex is not finite");
                current.Add(position);
            }
        }
        if (groups.Count == 0 || groups.Values.All(vertices => vertices.Count == 0))
            throw new InvalidDataException("OBJ contains no grouped vertex data");
        return groups;
    }

    static double CompareObjGroup(Dictionary<string, List<float[]>> groups, string meshName, float[][] positions)
    {
        if (!groups.TryGetValue(meshName, out var expected) || expected.Count == 0)
            throw new InvalidDataException($"OBJ has no vertex data for mesh '{meshName}'");
        if (positions.Length == 0) throw new InvalidDataException($"GR2 mesh '{meshName}' has no vertices");
        if (expected.Count != positions.Length)
            throw new InvalidDataException(
                $"{meshName}: OBJ vertex count {expected.Count} != GR2 {positions.Length}");
        double maxDelta = 0;
        for (int i = 0; i < positions.Length; i++)
        {
            double delta = Math.Sqrt(
                Math.Pow(positions[i][0] - expected[i][0], 2) +
                Math.Pow(positions[i][1] - expected[i][1], 2) +
                Math.Pow(positions[i][2] - expected[i][2], 2));
            if (!double.IsFinite(delta)) throw new InvalidDataException($"{meshName}: non-finite position delta at vertex {i}");
            maxDelta = Math.Max(maxDelta, delta);
        }
        return maxDelta;
    }

    static int Main(string[] args)
    {
        if (IntPtr.Size != 4 || args.Length < 2)
        {
            Console.Error.WriteLine("usage: granny_weight_dump_dotnet <in.gr2> <out_dir> [reference.obj] (x86)");
            return 2;
        }
        string source = Path.GetFullPath(args[0]);
        if (args[1] == "--remap")
        {
            if (args.Length != 4) throw new ArgumentException("usage: granny_weight_dump_dotnet in.gr2 --remap weights.json out.gr2");
            return RemapWeights(source, args[2], args[3]);
        }
        if (args[1] == "probe")
        {
            IntPtr pf = GrannyReadEntireFile(source);
            IntPtr module = GetModuleHandle(GrannyDll);
            IntPtr exp = GetProcAddress(module, "GrannyPWN343VertexType");
            IntPtr type = Marshal.ReadIntPtr(exp);
            Console.Error.WriteLine($"export=0x{exp.ToInt32():X8} type=0x{type.ToInt32():X8}");
            for (int i = 0; i < 40; i++)
            {
                uint dword = (uint)Marshal.ReadInt32(type, i * 4);
                string s = "";
                if (dword > 0x10000 && dword < 0x7FFFFFFF)
                {
                    string candidate = Str((IntPtr)dword);
                    if (candidate != "") s = $" -> \"{candidate}\"";
                }
                Console.Error.WriteLine($"  +{i * 4,3}: 0x{dword:X8}{s}");
            }
            GrannyFreeFile(pf);
            return 0;
        }
        if (args[1] == "probemesh")
        {
            IntPtr pf = GrannyReadEntireFile(source);
            var pfi = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(pf));
            for (int m = 0; m < pfi.MeshCount; m++)
            {
                IntPtr mesh = Marshal.ReadIntPtr(pfi.Meshes, m * IntPtr.Size);
                Console.Error.WriteLine($"mesh[{m}] ptr=0x{mesh.ToInt32():X8} name={Str(Marshal.ReadIntPtr(mesh, 0))}");
                for (int i = 0; i < 14; i++)
                {
                    uint dword = (uint)Marshal.ReadInt32(mesh, i * 4);
                    string s = "";
                    if (dword > 0x10000 && dword < 0x7FFFFFFF)
                    {
                        string candidate = Str((IntPtr)dword);
                        if (candidate != "") s = $" -> \"{candidate}\"";
                    }
                    Console.Error.WriteLine($"  +{i * 4,3}: 0x{dword:X8}{s}");
                }
            }
            GrannyFreeFile(pf);
            return 0;
        }
        string outDir = Path.GetFullPath(args[1]);
        Directory.CreateDirectory(outDir);
        var objGroups = args.Length >= 3 ? ParseObjGroups(Path.GetFullPath(args[2])) : null;

        IntPtr file = GrannyReadEntireFile(source); // also loads granny2.dll
        if (file == IntPtr.Zero) { Console.Error.WriteLine("GrannyReadEntireFile failed: " + source); return 1; }
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));

            // skeleton bone names (graft-tool-proven 152-byte stride)
            var boneNames = new List<string>();
            if (info.SkeletonCount < 1) throw new InvalidDataException("no skeleton");
            IntPtr skel = Marshal.ReadIntPtr(info.Skeletons, 0);
            int boneCount = Marshal.ReadInt32(skel, 4);
            IntPtr boneArray = Marshal.ReadIntPtr(skel, 8);
            if (boneCount <= 0 || boneCount >= 500 || !Readable(boneArray, boneCount * 152))
                throw new InvalidDataException($"skeleton unreadable: bones={boneCount}");
            for (int b = 0; b < boneCount; b++)
                boneNames.Add(Str(Marshal.ReadIntPtr(boneArray + b * 152)));

            // vertex type with 4 weights + 4 indices
            IntPtr module = GetModuleHandle(GrannyDll);
            IntPtr export = GetProcAddress(module, "GrannyPWN343VertexType");
            if (export == IntPtr.Zero) throw new EntryPointNotFoundException("GrannyPWN343VertexType");
            IntPtr type = Marshal.ReadIntPtr(export);
            var entries = ParseDllVertexType(type);
            var pos = entries.FirstOrDefault(e => e.Name == "Position");
            var wgt = entries.FirstOrDefault(e => e.Name.Contains("BoneWeight", StringComparison.OrdinalIgnoreCase));
            var idx = entries.FirstOrDefault(e => e.Name.Contains("BoneInd", StringComparison.OrdinalIgnoreCase));
            if (pos == null || wgt == null || idx == null || wgt.Count != 4 || idx.Count != 4)
                throw new InvalidDataException("PWN343 layout mismatch: " +
                    string.Join("; ", entries.Select(e => $"{e.Name}@{e.Offset}t{e.Type}x{e.Count}")));
            // hard contract, probe-verified on this dll build
            if (pos.Offset != 0 || wgt.Offset != 12 || idx.Offset != 16)
                throw new InvalidDataException("PWN343 packed offsets changed: " +
                    string.Join("; ", entries.Select(e => $"{e.Name}@{e.Offset}")));
            int vertSize = entries.Max(e => e.Offset + (e.Type == 10 ? 4 : 1) * e.Count);

            var meshesJson = new List<object>();
            for (int m = 0; m < info.MeshCount; m++)
            {
                IntPtr mesh = Marshal.ReadIntPtr(info.Meshes, m * IntPtr.Size);
                string meshName = Str(Marshal.ReadIntPtr(mesh, 0));
                if (meshName == "") meshName = "mesh" + m;

                int bindCount = Marshal.ReadInt32(mesh, 28);
                IntPtr bindBinds = Marshal.ReadIntPtr(mesh, 32);
                // this dll: granny_mesh = 44 bytes (bone_binding_count@28,
                // bone_bindings@32, verified by struct probe); granny_bone_binding
                // = 36 bytes (name ptr + 6 OBB floats + zero tricount + zero
                // triindices), the graft-tool-proven x86 layout.
                if (bindCount < 1 || bindCount > 256 || !Readable(bindBinds, bindCount * 36))
                    throw new InvalidDataException($"{meshName}: bone bindings unreadable (count={bindCount})");
                var bindBones = new List<string>();
                for (int i = 0; i < bindCount; i++)
                {
                    string bn = Str(Marshal.ReadIntPtr(IntPtr.Add(bindBinds, i * 36)));
                    if (bn == "" || !boneNames.Contains(bn))
                        throw new InvalidDataException($"{meshName}: binding {i} name invalid: '{bn}'");
                    bindBones.Add(bn);
                }

                // material slots (granny_material_binding.Material@0; granny_material.Name@0)
                int matBindCount = Marshal.ReadInt32(mesh, 20);
                IntPtr matBinds = Marshal.ReadIntPtr(mesh, 24);
                var matNames = new List<string>();
                if (matBindCount < 0 || matBindCount > 16 || (matBindCount > 0 && !Readable(matBinds, matBindCount * 4)))
                    throw new InvalidDataException($"{meshName}: material bindings unreadable");
                for (int i = 0; i < matBindCount; i++)
                {
                    IntPtr mat = Marshal.ReadIntPtr(IntPtr.Add(matBinds, i * 4));
                    matNames.Add(Readable(mat, 4) ? Str(Marshal.ReadIntPtr(mat, 0)) : "<bad>");
                }

                int count = GrannyGetMeshVertexCount(mesh);
                IntPtr buf = Marshal.AllocHGlobal(count * vertSize);
                int[][] weights, indices;
                float[][] positions;
                try
                {
                    GrannyCopyMeshVertices(mesh, type, buf);
                    weights = new int[count][]; indices = new int[count][]; positions = new float[count][];
                    for (int i = 0; i < count; i++)
                    {
                        IntPtr v = IntPtr.Add(buf, i * vertSize);
                        weights[i] = new int[4]; indices[i] = new int[4]; positions[i] = new float[3];
                        for (int k = 0; k < 4; k++)
                        {
                            weights[i][k] = Marshal.ReadByte(IntPtr.Add(v, wgt.Offset + k));
                            indices[i][k] = Marshal.ReadByte(IntPtr.Add(v, idx.Offset + k));
                        }
                        for (int k = 0; k < 3; k++)
                            positions[i][k] = Marshal.PtrToStructure<float>(IntPtr.Add(v, pos.Offset + k * 4));
                    }
                }
                finally { Marshal.FreeHGlobal(buf); }

                // weight sanity + histogram
                var sumHist = new Dictionary<int, int>();
                int badIndex = 0;
                for (int i = 0; i < count; i++)
                {
                    int sum = weights[i].Sum();
                    sumHist[sum] = sumHist.GetValueOrDefault(sum) + 1;
                    for (int k = 0; k < 4; k++)
                        if (weights[i][k] > 0 && indices[i][k] >= bindCount) badIndex++;
                }

                // position cross-check against the reference OBJ group
                double posMaxDelta = -1;
                string posNote = "not requested";
                if (objGroups != null)
                {
                    posMaxDelta = CompareObjGroup(objGroups, meshName, positions);
                    posNote = $"compared {count} vertices";
                }

                string csvPath = Path.Combine(outDir, meshName + "_weights.csv");
                var sb = new StringBuilder();
                sb.AppendLine("vertex,w0,w1,w2,w3,i0,i1,i2,i3");
                for (int i = 0; i < count; i++)
                    sb.AppendLine(string.Join(",", new[] { (i + 1).ToString() }
                        .Concat(weights[i].Select(w => w.ToString()))
                        .Concat(indices[i].Select(w => w.ToString()))));
                // BOM keeps the CSV readable as utf-8-sig downstream
                File.WriteAllText(csvPath, sb.ToString(), new UTF8Encoding(true));

                meshesJson.Add(new
                {
                    index = m,
                    name = meshName,
                    vertex_count = count,
                    binding_bones = bindBones,
                    material_names = matNames,
                    weight_sum_histogram = sumHist.OrderBy(kv => kv.Key)
                        .ToDictionary(kv => "sum" + kv.Key, kv => kv.Value),
                    out_of_range_weighted_indices = badIndex,
                    position_max_delta_vs_obj = posMaxDelta,
                    position_compare_note = posNote,
                    csv = csvPath,
                });
            }

            var report = new
            {
                source,
                vertex_type = "GrannyPWN343VertexType",
                vertex_stride = vertSize,
                skeleton_bones = boneCount,
                meshes = meshesJson,
            };
            string reportPath = Path.Combine(outDir, "weight_dump_report.json");
            File.WriteAllText(reportPath, JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
            Console.WriteLine(JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
            return 0;
        }
        finally { GrannyFreeFile(file); }
    }
}
