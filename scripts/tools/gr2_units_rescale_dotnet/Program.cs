using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;

// Converts a GR2 from one unit convention into another by scaling every
// length-bearing quantity and optionally rewriting the container metadata,
// so a grafted model can be handed over in the *family* convention of the
// slot it is going into (hwaseong lv5 damaged, 2026-10-11: a rig grafted from
// the official east_fort container kept ESPostExport/1.5625 while the intact
// model of the family is 3D Studio MAX/39.37008, so the damaged model
// rendered ~25x off).
//
// Scaled: vertex Position, bone rest local translation, inverse-world
// translation (elements 12..14), mesh bone-binding OBB min/max.
// Untouched: rotations, normals, UVs, topology, materials, bone names,
// vertex layout. Refused: any file carrying animation or track data.
//
// bone_inverse_world_left_multiply optionally pre-multiplies every bone's
// inverse-world 4x4 by one constant matrix (raw 16-float layout, so the same
// arithmetic the file uses). Used to bake the family bind convention into a
// rig exported in the other one: hwaseong lv5 damaged, 2026-10-12, where the
// healthy siblings (intact, old accepted, legacy) all satisfy
// inverse_world * world == C (the 120-degree cyclic matrix) while the rebuilt
// damaged rig satisfied == I, so the engine placed it rotated into the ground.
//
// The vertex buffer is located by matching the raw bytes against the
// positions the Granny SDK reports for the same mesh, and after writing the
// output is re-read and every scaled field is compared against the input, so
// a wrong (offset, stride) guess cannot pass silently.
//
// Usage: gr2_units_rescale_dotnet <in.gr2> <params.json> <out.gr2>

internal static class Program
{
    private const string GrannyDll = "granny2.dll";
    private const int BoneSize = 152;
    private const int BonePositionOffset = 12;
    private const int BoneScaleShearOffset = 40;
    private const int BoneInverseWorldOffset = 76;
    private const int BoneBindingSize = 36;
    private const int BindingObbMinOffset = 4;
    private const int BindingObbMaxOffset = 16;
    private const int ArtToolUpmOffset = 16;
    private const int ArtToolOriginOffset = 20;
    private const int ArtToolRightOffset = 32;
    private const int ArtToolUpOffset = 44;
    private const int ArtToolBackOffset = 56;
    private const int Sections = 8;

    [StructLayout(LayoutKind.Sequential)]
    private struct Variant { public IntPtr Type, Object; }

    [StructLayout(LayoutKind.Sequential)]
    private struct FileInfo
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
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern int GrannyGetMeshVertexCount(IntPtr mesh);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyCopyMeshVertices(IntPtr mesh, IntPtr vertexType, IntPtr destination);
    [DllImport("kernel32.dll", CharSet = CharSet.Ansi)]
    private static extern IntPtr GetModuleHandle(string name);
    [DllImport("kernel32.dll", CharSet = CharSet.Ansi)]
    private static extern IntPtr GetProcAddress(IntPtr module, string name);
    [DllImport("kernel32.dll")]
    [return: MarshalAs(UnmanagedType.I1)]
    private static extern bool IsBadReadPtr(IntPtr ptr, UIntPtr size);

    private sealed class Params
    {
        public float? scale { get; set; }
        public float[]? world_pivot { get; set; }
        public float? units_per_meter { get; set; }
        public string? art_tool_name { get; set; }
        public float[]? art_tool_origin { get; set; }
        public float[]? art_tool_right { get; set; }
        public float[]? art_tool_up { get; set; }
        public float[]? art_tool_back { get; set; }
        public int? model_initial_placement_flags { get; set; }
        public float[]? model_initial_placement_orientation { get; set; }
        public float[]? model_initial_placement_position { get; set; }
        public float[]? bone_inverse_world_left_multiply { get; set; }
        public Dictionary<string, string>? texture_retarget { get; set; }
    }

    private static IntPtr PtrAt(IntPtr array, int index) => Marshal.ReadIntPtr(array, index * IntPtr.Size);
    private static string Str(IntPtr p) => p == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(p) ?? "";
    private static string Sha(string p) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(p)));

    private static IntPtr GrannyMagic()
    {
        IntPtr e = GetProcAddress(GetModuleHandle(GrannyDll), "GrannyGRNFileMV_ThisPlatform");
        if (e == IntPtr.Zero) throw new EntryPointNotFoundException("GrannyGRNFileMV_ThisPlatform");
        return Marshal.ReadIntPtr(e);
    }

    private static readonly HashSet<string> ParamKeys = typeof(Params)
        .GetProperties(BindingFlags.Public | BindingFlags.Instance)
        .Select(property => property.Name)
        .ToHashSet(StringComparer.Ordinal);

    // Existing callers keep free-form notes next to the real keys; accept these
    // exact three names, but reject every other unknown key so a typo cannot
    // silently fall back to scale=1.0.
    private static readonly HashSet<string> LegacyAnnotationKeys = new(StringComparer.Ordinal)
    {
        "donor_base_es", "translation_common_m", "translation_damage_raw",
    };

    private static Params ParseParams(string path)
    {
        string text = File.ReadAllText(path);
        using var document = JsonDocument.Parse(text);
        if (document.RootElement.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException($"params {path}: top-level JSON value must be an object");
        var seen = new HashSet<string>(StringComparer.Ordinal);
        var unknown = new List<string>();
        foreach (var property in document.RootElement.EnumerateObject())
        {
            if (!seen.Add(property.Name))
                throw new InvalidDataException($"params {path}: duplicate key '{property.Name}'");
            if (!ParamKeys.Contains(property.Name) && !LegacyAnnotationKeys.Contains(property.Name))
                unknown.Add(property.Name);
        }
        if (unknown.Count != 0)
            throw new InvalidDataException(
                $"params {path}: unknown key(s) {string.Join(", ", unknown.Select(key => $"'{key}'"))}; " +
                "a misspelled key would otherwise be silently ignored");
        try
        {
            return JsonSerializer.Deserialize<Params>(text)
                ?? throw new InvalidDataException($"params {path}: null object");
        }
        catch (JsonException ex)
        {
            throw new InvalidDataException($"params {path}: {ex.Message}", ex);
        }
    }

    private static void RequireFloats(float[]? values, int count, string name)
    {
        if (values is null) return;
        if (values.Length != count)
            throw new InvalidDataException($"params: {name} needs {count} floats, got {values.Length}");
        if (values.Any(value => !float.IsFinite(value)))
            throw new InvalidDataException($"params: {name} contains a non-finite value");
    }

    private static void ValidateParams(Params prm)
    {
        if (prm.scale is not float scale)
            throw new InvalidDataException("params: missing required key 'scale'");
        if (!float.IsFinite(scale) || scale <= 0f)
            throw new InvalidDataException($"params: scale must be finite and positive, got {scale}");
        if (prm.units_per_meter is float upm && (!float.IsFinite(upm) || upm <= 0f))
            throw new InvalidDataException($"params: units_per_meter must be finite and positive, got {upm}");
        if (prm.model_initial_placement_flags is int flags && flags < 0)
            throw new InvalidDataException($"params: model_initial_placement_flags must be non-negative, got {flags}");
        RequireFloats(prm.world_pivot, 3, "world_pivot");
        RequireFloats(prm.art_tool_origin, 3, "art_tool_origin");
        RequireFloats(prm.art_tool_right, 3, "art_tool_right");
        RequireFloats(prm.art_tool_up, 3, "art_tool_up");
        RequireFloats(prm.art_tool_back, 3, "art_tool_back");
        RequireFloats(prm.model_initial_placement_orientation, 4, "model_initial_placement_orientation");
        RequireFloats(prm.model_initial_placement_position, 3, "model_initial_placement_position");
        RequireFloats(prm.bone_inverse_world_left_multiply, 16, "bone_inverse_world_left_multiply");
        if (prm.world_pivot is not null && prm.bone_inverse_world_left_multiply is not null)
            throw new InvalidDataException("world_pivot cannot be combined with bone_inverse_world_left_multiply");
        if (prm.bone_inverse_world_left_multiply is { } left
            && (left[12] != 0f || left[13] != 0f || left[14] != 0f || left[15] != 1f))
            throw new InvalidDataException("bone_inverse_world_left_multiply must be a pure rotation (last row 0,0,0,1) so the scaled translation stays verifiable");
        if (prm.texture_retarget is { Count: > 0 } retarget)
        {
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var pair in retarget)
            {
                if (string.IsNullOrWhiteSpace(pair.Key) || string.IsNullOrWhiteSpace(pair.Value))
                    throw new InvalidDataException("texture_retarget keys and values must be non-empty strings");
                if (!seen.Add(pair.Key))
                    throw new InvalidDataException($"texture_retarget: duplicate key ignoring case: {pair.Key}");
            }
        }
    }

    private static float[] ReadFloats(IntPtr addr, int count)
    {
        var values = new float[count];
        for (int i = 0; i < count; i++) values[i] = Marshal.PtrToStructure<float>(IntPtr.Add(addr, i * 4));
        return values;
    }

    private static void WriteFloats(IntPtr addr, float[] values)
    {
        for (int i = 0; i < values.Length; i++) Marshal.StructureToPtr(values[i], IntPtr.Add(addr, i * 4), false);
    }

    private static string Fmt(float[] v) => "[" + string.Join(", ", v.Select(x => x.ToString("0.####", System.Globalization.CultureInfo.InvariantCulture))) + "]";

    // SDK-reported positions for a mesh: the ground truth the raw vertex buffer
    // must reproduce, which is what identifies (pointer offset, stride).
    private static float[] SdkPositions(IntPtr mesh, int count)
    {
        IntPtr module = GetModuleHandle(GrannyDll);
        IntPtr export = GetProcAddress(module, "GrannyP3VertexType");
        if (export == IntPtr.Zero) throw new EntryPointNotFoundException("GrannyP3VertexType");
        IntPtr p3Type = Marshal.ReadIntPtr(export);
        IntPtr buffer = Marshal.AllocHGlobal(count * 12);
        try
        {
            GrannyCopyMeshVertices(mesh, p3Type, buffer);
            var positions = new float[count * 3];
            Marshal.Copy(buffer, positions, 0, positions.Length);
            return positions;
        }
        finally { Marshal.FreeHGlobal(buffer); }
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

    private static (int offset, int stride) LocateVertexBuffer(IntPtr vertexData, IntPtr mesh, int count, float[] reference, string meshName)
    {
        var matches = new List<(int offset, int stride)>();
        for (int offset = 0; offset <= 40; offset += 4)
        {
            IntPtr vertices = Marshal.ReadIntPtr(vertexData, offset);
            if (vertices == IntPtr.Zero || IsBadReadPtr(vertices, (UIntPtr)12)) continue;
            for (int stride = 12; stride <= 96; stride += 4)
            {
                IntPtr last = IntPtr.Add(vertices, (count - 1) * stride + 8);
                if (IsBadReadPtr(last, (UIntPtr)4)) continue;
                if (MaxPositionError(vertices, count, stride, reference) < 1e-4) matches.Add((offset, stride));
            }
        }
        if (matches.Count != 1)
        {
            throw new InvalidDataException($"mesh {meshName}: vertex buffer discovery matched {matches.Count} candidates " +
                                           $"[{string.Join(";", matches)}] (expected exactly one)");
        }
        return matches[0];
    }

    private static int FindPointerOffset(IntPtr structure, HashSet<IntPtr> expected, int byteLimit)
    {
        for (int offset = 0; offset <= byteLimit - IntPtr.Size; offset += IntPtr.Size)
        {
            if (expected.Contains(Marshal.ReadIntPtr(structure, offset))) return offset;
        }
        return -1;
    }

    private static int Main(string[] args)
    {
        if (IntPtr.Size != 4)
        {
            Console.Error.WriteLine("Run as x86; the compatible Granny runtime is 32-bit.");
            return 2;
        }
        if (args.Length != 3)
        {
            Console.Error.WriteLine("usage: gr2_units_rescale_dotnet <in.gr2> <params.json> <out.gr2>");
            return 2;
        }
        string source = Path.GetFullPath(args[0]);
        Params prm;
        try
        {
            prm = ParseParams(args[1]);
            ValidateParams(prm);
        }
        catch (Exception ex) when (ex is InvalidDataException or JsonException or IOException)
        {
            Console.Error.WriteLine($"ERROR: {ex.Message}");
            return 2;
        }
        string output = Path.GetFullPath(args[2]);
        if (string.Equals(source, output, StringComparison.OrdinalIgnoreCase))
        {
            Console.Error.WriteLine("ERROR: input and output must be different files");
            return 2;
        }
        if (File.Exists(output) || Directory.Exists(output))
        {
            Console.Error.WriteLine($"ERROR: output exists: {output}");
            return 2;
        }
        if (!File.Exists(source))
        {
            Console.Error.WriteLine($"ERROR: input not found: {source}");
            return 2;
        }
        float k = prm.scale!.Value;
        float[]? pivot = prm.world_pivot;

        IntPtr file = GrannyReadEntireFile(source);
        if (file == IntPtr.Zero) throw new InvalidDataException("GrannyReadEntireFile failed");
        var report = new Dictionary<string, object>();
        report["params"] = Path.GetFullPath(args[1]);
        report["params_sha256"] = Sha(args[1]);
        report["scale"] = k;
        float[] boundsBefore, boundsAfter;
        double boneP50Before, boneP50After;
        float[] bonePositionsBefore = Array.Empty<float>();
        float[] boneInverseWorldBefore = Array.Empty<float>();
        float[]? inverseWorldExpected = null;
        float[]? pivotLocalExpected = null;
        float[]? pivotInverseExpected = null;
        var meshOffsets = new List<(int index, int offset, int stride, int count, string name)>();
        var before = new List<float[]>();
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            if (info.AnimationCount != 0 || info.TrackGroupCount != 0)
                throw new InvalidDataException($"refusing to convert a file with animation ({info.AnimationCount}) or track groups ({info.TrackGroupCount}): lengths inside track data are not scaled");
            if (info.SkeletonCount != 1 || info.ModelCount != 1 || info.MeshCount == 0)
                throw new InvalidDataException($"unexpected container shape: skeletons={info.SkeletonCount} models={info.ModelCount} meshes={info.MeshCount}");

            // ---- container metadata ----
            if (prm.units_per_meter is float upm)
            {
                float old = Marshal.PtrToStructure<float>(IntPtr.Add(info.ArtToolInfo, ArtToolUpmOffset));
                Marshal.StructureToPtr(upm, IntPtr.Add(info.ArtToolInfo, ArtToolUpmOffset), false);
                report["units_per_meter"] = $"{old} -> {upm}";
            }
            if (prm.art_tool_name is string name)
            {
                string old = Str(Marshal.ReadIntPtr(info.ArtToolInfo, 0));
                Marshal.WriteIntPtr(info.ArtToolInfo, 0, Marshal.StringToHGlobalAnsi(name));
                report["art_tool_name"] = $"{old} -> {name}";
            }
            foreach (var (values, offset, label) in new[]
            {
                (prm.art_tool_origin, ArtToolOriginOffset, "origin"),
                (prm.art_tool_right, ArtToolRightOffset, "right"),
                (prm.art_tool_up, ArtToolUpOffset, "up"),
                (prm.art_tool_back, ArtToolBackOffset, "back"),
            })
            {
                if (values is null) continue;
                if (values.Length != 3) throw new InvalidDataException($"art_tool_{label} needs 3 floats");
                var old = ReadFloats(IntPtr.Add(info.ArtToolInfo, offset), 3);
                WriteFloats(IntPtr.Add(info.ArtToolInfo, offset), values);
                report[$"art_tool_{label}"] = $"{Fmt(old)} -> {Fmt(values)}";
            }

            // ---- embedded texture paths ----
            // granny_texture begins with the FromFileName string pointer (same
            // layout the material-name dump reads). Overwriting the pointer is
            // the same pattern as art_tool_name above; the data-tree writer
            // then serializes the new path. hwaseong lv5 damaged, 2026-10-12:
            // the rebuilt rig kept the donor's east_fort/falconet texture paths
            // (authoritative over the .material sidecar), so the model rendered
            // as red sandstone walls with a black gate tower in game.
            if (prm.texture_retarget is { Count: > 0 } retarget)
            {
                var matched = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                for (int i = 0; i < info.TextureCount; i++)
                {
                    IntPtr texture = PtrAt(info.Textures, i);
                    string oldPath = Str(Marshal.ReadIntPtr(texture, 0));
                    foreach (var pair in retarget)
                    {
                        if (!oldPath.Contains(pair.Key, StringComparison.OrdinalIgnoreCase)) continue;
                        Marshal.WriteIntPtr(texture, 0, Marshal.StringToHGlobalAnsi(pair.Value));
                        matched.Add(pair.Key);
                        report[$"texture_retarget[{i}]"] = $"{oldPath} -> {pair.Value}";
                    }
                }
                var unmatched = retarget.Keys.Where(key => !matched.Contains(key)).ToArray();
                if (unmatched.Length != 0)
                    throw new InvalidDataException($"texture_retarget matched no embedded texture: {string.Join(", ", unmatched)}");
            }

            var skeletonPointers = new HashSet<IntPtr>();
            for (int i = 0; i < info.SkeletonCount; i++) skeletonPointers.Add(PtrAt(info.Skeletons, i));
            var modelAddress = PtrAt(info.Models, 0);
            int skeletonOffset = FindPointerOffset(modelAddress, skeletonPointers, 128);
            if (skeletonOffset < 0) throw new InvalidDataException("cannot locate the model skeleton pointer");
            int transformOffset = skeletonOffset + IntPtr.Size;
            if (prm.model_initial_placement_flags is int ipFlags)
            {
                Marshal.WriteInt32(modelAddress, transformOffset, ipFlags);
                report["initial_placement_flags"] = ipFlags;
            }
            if (prm.model_initial_placement_position is float[] ipPos)
            {
                WriteFloats(IntPtr.Add(modelAddress, transformOffset + 4), ipPos);
                report["initial_placement_position"] = Fmt(ipPos);
            }
            if (prm.model_initial_placement_orientation is float[] ipOrient)
            {
                WriteFloats(IntPtr.Add(modelAddress, transformOffset + 16), ipOrient);
                report["initial_placement_orientation"] = Fmt(ipOrient);
            }

            // ---- vertices ----
            for (int i = 0; i < info.MeshCount; i++)
            {
                IntPtr meshAddress = PtrAt(info.Meshes, i);
                var mesh = Marshal.PtrToStructure<Mesh>(meshAddress);
                string meshName = Str(mesh.Name);
                int count = GrannyGetMeshVertexCount(meshAddress);
                if (count <= 0) throw new InvalidDataException($"mesh {meshName}: vertex count {count}");
                float[] reference = SdkPositions(meshAddress, count);
                var (offset, stride) = LocateVertexBuffer(mesh.PrimaryVertexData, meshAddress, count, reference, meshName);
                IntPtr vertices = Marshal.ReadIntPtr(mesh.PrimaryVertexData, offset);
                var positions = new float[count * 3];
                for (int v = 0; v < count; v++)
                {
                    IntPtr addr = IntPtr.Add(vertices, v * stride);
                    for (int c = 0; c < 3; c++)
                    {
                        float value = Marshal.PtrToStructure<float>(IntPtr.Add(addr, c * 4));
                        positions[v * 3 + c] = value;
                        float pivotOffset = pivot is null ? 0f : (1f - k) * pivot[c];
                        Marshal.StructureToPtr(value * k + pivotOffset, IntPtr.Add(addr, c * 4), false);
                    }
                }
                before.Add(positions);
                meshOffsets.Add((i, offset, stride, count, meshName));
            }
            report["meshes"] = meshOffsets.Select(m => $"mesh[{m.index}] {m.name}: count={m.count} offset={m.offset} stride={m.stride}").ToArray();

            // ---- skeleton: rest translations and inverse-world translations ----
            // The rig declares no shear: a non-identity ScaleShear would mean the
            // visible size comes from the pose, not from the geometry we scale.
            float[]? leftMultiply = prm.bone_inverse_world_left_multiply;
            IntPtr skel = PtrAt(info.Skeletons, 0);
            int boneCount = Marshal.ReadInt32(skel, 4);
            IntPtr bones = Marshal.ReadIntPtr(skel, 8);
            bonePositionsBefore = new float[boneCount * 3];
            boneInverseWorldBefore = new float[boneCount * 3];
            var oldInverseWorlds = new float[boneCount][];
            if (leftMultiply is not null) inverseWorldExpected = new float[boneCount * 16];
            for (int b = 0; b < boneCount; b++)
            {
                IntPtr addr = IntPtr.Add(bones, b * BoneSize);
                for (int c = 0; c < 9; c++)
                {
                    float value = Marshal.PtrToStructure<float>(IntPtr.Add(addr, BoneScaleShearOffset + c * 4));
                    float identity = c % 4 == 0 ? 1f : 0f;
                    if (Math.Abs(value - identity) > 1e-5)
                        throw new InvalidDataException($"bone {b}: non-identity ScaleShear element {c} = {value}");
                }
                oldInverseWorlds[b] = ReadFloats(IntPtr.Add(addr, BoneInverseWorldOffset), 16);
                for (int c = 0; c < 3; c++)
                {
                    float value = Marshal.PtrToStructure<float>(IntPtr.Add(addr, BonePositionOffset + c * 4));
                    bonePositionsBefore[b * 3 + c] = value;
                    if (pivot is null) Marshal.StructureToPtr(value * k, IntPtr.Add(addr, BonePositionOffset + c * 4), false);
                }
                for (int c = 0; c < 3; c++)
                {
                    IntPtr iwAddr = IntPtr.Add(addr, BoneInverseWorldOffset + (12 + c) * 4);
                    float value = Marshal.PtrToStructure<float>(iwAddr);
                    boneInverseWorldBefore[b * 3 + c] = value;
                    if (pivot is null) Marshal.StructureToPtr(value * k, iwAddr, false);
                }
                if (leftMultiply is not null)
                {
                    var current = ReadFloats(IntPtr.Add(addr, BoneInverseWorldOffset), 16);
                    for (int row = 0; row < 4; row++)
                        for (int column = 0; column < 4; column++)
                        {
                            float sum = 0f;
                            for (int n = 0; n < 4; n++) sum += leftMultiply[row * 4 + n] * current[n * 4 + column];
                            inverseWorldExpected![b * 16 + row * 4 + column] = sum;
                            Marshal.StructureToPtr(sum, IntPtr.Add(addr, BoneInverseWorldOffset + (row * 4 + column) * 4), false);
                        }
                }
            }
            if (pivot is not null)
            {
                pivotLocalExpected = new float[boneCount * 3];
                pivotInverseExpected = new float[boneCount * 16];
                var localRotations = new float[boneCount][];
                var worldRotations = new float[boneCount][];
                var inverseWorldRotations = new float[boneCount][];
                var oldWorldPositions = new float[boneCount * 3];
                var newWorldPositions = new float[boneCount * 3];
                double sourceInverseDeviation = 0.0;
                for (int b = 0; b < boneCount; b++)
                {
                    IntPtr addr = IntPtr.Add(bones, b * BoneSize);
                    int parent = Marshal.ReadInt32(IntPtr.Add(addr, 4));
                    if (parent >= b) throw new InvalidDataException($"bone {b}: parent {parent} is not topologically ordered");
                    var localRotation = QuaternionRotationTransposed(ReadFloats(IntPtr.Add(addr, 24), 4));
                    localRotations[b] = localRotation;
                    worldRotations[b] = parent < 0 ? localRotation : Multiply3(worldRotations[parent], localRotation);
                    inverseWorldRotations[b] = Invert3(worldRotations[b]);
                    for (int c = 0; c < 3; c++)
                    {
                        float oldPosition = bonePositionsBefore[b * 3 + c];
                        if (parent >= 0)
                            for (int n = 0; n < 3; n++) oldPosition += oldWorldPositions[parent * 3 + n] * localRotation[n * 3 + c];
                        oldWorldPositions[b * 3 + c] = oldPosition;
                        newWorldPositions[b * 3 + c] = pivot[c] + (oldPosition - pivot[c]) * k;
                    }
                    var expectedOldInverse = TransformMatrix(inverseWorldRotations[b], oldWorldPositions, b * 3, true);
                    for (int c = 0; c < 16; c++)
                    {
                        double deviation = Math.Abs(expectedOldInverse[c] - oldInverseWorlds[b][c]);
                        if (deviation > 0.001) throw new InvalidDataException($"bone {b} inverse mismatch at {c}: {deviation}; expected={Fmt(expectedOldInverse)}; actual={Fmt(oldInverseWorlds[b])}");
                        sourceInverseDeviation = Math.Max(sourceInverseDeviation, deviation);
                    }
                }
                if (sourceInverseDeviation > 0.001) throw new InvalidDataException($"source local transforms and inverse-world matrices disagree: {sourceInverseDeviation}");
                report["source_inverse_world_max_deviation"] = sourceInverseDeviation;
                for (int b = 0; b < boneCount; b++)
                {
                    IntPtr addr = IntPtr.Add(bones, b * BoneSize);
                    int parent = Marshal.ReadInt32(IntPtr.Add(addr, 4));
                    for (int c = 0; c < 3; c++)
                    {
                        float local = newWorldPositions[b * 3 + c];
                        if (parent >= 0)
                            for (int n = 0; n < 3; n++) local -= newWorldPositions[parent * 3 + n] * localRotations[b][n * 3 + c];
                        pivotLocalExpected[b * 3 + c] = local;
                        Marshal.StructureToPtr(local, IntPtr.Add(addr, BonePositionOffset + c * 4), false);
                    }
                    var expectedInverse = TransformMatrix(inverseWorldRotations[b], newWorldPositions, b * 3, true);
                    Array.Copy(expectedInverse, 0, pivotInverseExpected, b * 16, 16);
                    WriteFloats(IntPtr.Add(addr, BoneInverseWorldOffset), expectedInverse);
                }
                report["world_pivot"] = Fmt(pivot);
            }
            report["bones"] = boneCount;
            if (leftMultiply is not null) report["bone_inverse_world_left_multiply"] = Fmt(leftMultiply);
            boneP50Before = Percentile50Norm(bonePositionsBefore);

            // ---- mesh bone-binding OBBs ----
            int obbs = 0;
            for (int i = 0; i < info.MeshCount; i++)
            {
                var mesh = Marshal.PtrToStructure<Mesh>(PtrAt(info.Meshes, i));
                for (int b = 0; b < mesh.BoneBindingCount; b++)
                {
                    IntPtr addr = IntPtr.Add(mesh.BoneBindings, b * BoneBindingSize);
                    for (int c = 0; c < 3; c++)
                    {
                        IntPtr lo = IntPtr.Add(addr, BindingObbMinOffset + c * 4);
                        IntPtr hi = IntPtr.Add(addr, BindingObbMaxOffset + c * 4);
                        Marshal.StructureToPtr(Marshal.PtrToStructure<float>(lo) * k, lo, false);
                        Marshal.StructureToPtr(Marshal.PtrToStructure<float>(hi) * k, hi, false);
                    }
                    obbs++;
                }
            }
            report["binding_obbs"] = obbs;

            boundsBefore = Bounds(before);

            GrannyGetDataTreeFromFile(file, out Variant root);
            IntPtr writer = GrannyBeginFileDataTreeWriting(root.Type, root.Object, 0, 0);
            if (writer == IntPtr.Zero) throw new InvalidOperationException("writer failed");
            bool ok;
            try
            {
                ok = GrannyWriteDataTreeToFile(writer, GrannyGetFileTypeTag(file), GrannyMagic(), output, Sections);
            }
            finally { GrannyEndFileDataTreeWriting(writer); }
            if (!ok || !File.Exists(output)) throw new IOException("write failed");
        }
        finally
        {
            GrannyFreeFile(file);
        }

        // ---- read back and verify every scaled field, plus "nothing else moved" ----
        IntPtr check = GrannyReadEntireFile(output);
        if (check == IntPtr.Zero) throw new InvalidDataException("verification reread failed");
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(check));
            var after = new List<float[]>();
            for (int i = 0; i < info.MeshCount; i++)
            {
                var mesh = Marshal.PtrToStructure<Mesh>(PtrAt(info.Meshes, i));
                string meshName = Str(mesh.Name);
                if (meshName != meshOffsets[i].name) throw new InvalidDataException($"mesh order changed: {meshName}");
                int count = GrannyGetMeshVertexCount(PtrAt(info.Meshes, i));
                if (count != meshOffsets[i].count) throw new InvalidDataException($"mesh {meshName}: count changed");
                IntPtr vertices = Marshal.ReadIntPtr(mesh.PrimaryVertexData, meshOffsets[i].offset);
                var positions = new float[count * 3];
                for (int v = 0; v < count; v++)
                {
                    IntPtr addr = IntPtr.Add(vertices, v * meshOffsets[i].stride);
                    for (int c = 0; c < 3; c++) positions[v * 3 + c] = Marshal.PtrToStructure<float>(IntPtr.Add(addr, c * 4));
                }
                after.Add(positions);
                double err = 0;
                for (int p = 0; p < positions.Length; p++)
                {
                    float pivotOffset = pivot is null ? 0f : (1f - k) * pivot[p % 3];
                    err = Math.Max(err, Math.Abs(positions[p] - (before[i][p] * k + pivotOffset)));
                }
                if (err > 1e-3) throw new InvalidDataException($"mesh {meshName}: scaled position round-trip error {err}");
            }
            boundsAfter = Bounds(after);
            IntPtr skel = PtrAt(info.Skeletons, 0);
            int boneCount = Marshal.ReadInt32(skel, 4);
            IntPtr bones = Marshal.ReadIntPtr(skel, 8);
            if (boneCount != bonePositionsBefore.Length / 3) throw new InvalidDataException("bone count changed");
            var bonePositions = new float[boneCount * 3];
            for (int b = 0; b < boneCount; b++)
            {
                IntPtr addr = IntPtr.Add(bones, b * BoneSize);
                for (int c = 0; c < 3; c++)
                {
                    bonePositions[b * 3 + c] = Marshal.PtrToStructure<float>(IntPtr.Add(addr, BonePositionOffset + c * 4));
                    double expected = pivotLocalExpected is null ? bonePositionsBefore[b * 3 + c] * k : pivotLocalExpected[b * 3 + c];
                    if (Math.Abs(bonePositions[b * 3 + c] - expected) > 1e-2)
                        throw new InvalidDataException($"bone {b}: rest translation did not scale ({bonePositions[b * 3 + c]} vs {expected})");
                }
                if (pivotInverseExpected is null)
                {
                    for (int c = 0; c < 3; c++)
                    {
                        IntPtr iwAddr = IntPtr.Add(addr, BoneInverseWorldOffset + (12 + c) * 4);
                        float value = Marshal.PtrToStructure<float>(iwAddr);
                        double expected = boneInverseWorldBefore[b * 3 + c] * k;
                        if (Math.Abs(value - expected) > 1e-2)
                            throw new InvalidDataException($"bone {b}: inverse-world translation did not scale ({value} vs {expected})");
                    }
                }
                if (pivotInverseExpected is not null || inverseWorldExpected is not null)
                {
                    var expectedMatrix = pivotInverseExpected ?? inverseWorldExpected;
                    for (int c = 0; c < 16; c++)
                    {
                        float value = Marshal.PtrToStructure<float>(IntPtr.Add(addr, BoneInverseWorldOffset + c * 4));
                        float expected = expectedMatrix![b * 16 + c];
                        if (Math.Abs(value - expected) > 1e-5)
                            throw new InvalidDataException($"bone {b}: inverse-world element {c} round-tripped as {value}, expected {expected}");
                    }
                }
            }
            if (prm.texture_retarget is { Count: > 0 } retargetCheck)
            {
                var names = new List<string>();
                for (int i = 0; i < info.TextureCount; i++) names.Add(Str(Marshal.ReadIntPtr(PtrAt(info.Textures, i), 0)));
                foreach (var pair in retargetCheck)
                {
                    if (names.Any(n => n.Contains(pair.Key, StringComparison.OrdinalIgnoreCase)))
                        throw new InvalidDataException($"old texture path survived the write: {pair.Key}");
                    if (!names.Any(n => n == pair.Value))
                        throw new InvalidDataException($"retargeted texture path missing from output: {pair.Value}");
                }
            }
            boneP50After = Percentile50Norm(bonePositions);
        }
        finally { GrannyFreeFile(check); }

        report["bounds_before"] = Fmt(boundsBefore);
        report["bounds_after"] = Fmt(boundsAfter);
        report["bounds_ratio"] = Fmt(new[] { boundsAfter[0] / boundsBefore[0], boundsAfter[1] / boundsBefore[1], boundsAfter[2] / boundsBefore[2] });
        report["bone_translation_norm_p50_before"] = boneP50Before;
        report["bone_translation_norm_p50_after"] = boneP50After;
        report["bone_ratio"] = boneP50Before == 0 ? 0 : boneP50After / boneP50Before;
        report["source"] = source;
        report["source_sha256"] = Sha(source);
        report["output"] = output;
        report["output_sha256"] = Sha(output);
        File.WriteAllText(output + ".rescale.json", JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        Console.WriteLine(JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        return 0;
    }

    private static float[] QuaternionRotationTransposed(float[] q)
    {
        if (q.Length != 4) throw new InvalidDataException("quaternion needs 4 floats");
        double norm = Math.Sqrt(q.Sum(x => x * x));
        if (norm < 1e-12) throw new InvalidDataException("zero quaternion");
        float x = (float)(q[0] / norm), y = (float)(q[1] / norm), z = (float)(q[2] / norm), w = (float)(q[3] / norm);
        return new[]
        {
            1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w),
            2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w),
            2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y),
        };
    }

    private static float[] Multiply3(float[] a, float[] b)
    {
        var result = new float[9];
        for (int row = 0; row < 3; row++)
            for (int column = 0; column < 3; column++)
                for (int n = 0; n < 3; n++) result[row * 3 + column] += a[row * 3 + n] * b[n * 3 + column];
        return result;
    }

    private static float[] TransformMatrix(float[] rotation, float[] positions, int positionOffset, bool inverseTranslation)
    {
        var result = new float[16];
        for (int row = 0; row < 3; row++)
            for (int column = 0; column < 3; column++) result[row * 4 + column] = rotation[row * 3 + column];
        for (int c = 0; c < 3; c++)
        {
            float value = 0f;
            for (int n = 0; n < 3; n++) value -= positions[positionOffset + n] * rotation[n * 3 + c];
            result[12 + c] = inverseTranslation ? value : positions[positionOffset + c];
        }
        result[15] = 1f;
        return result;
    }

    private static float[] Invert3(float[] m)
    {
        if (m.Length != 9) throw new InvalidDataException("Invert3 needs 9 floats");
        float determinant =
            m[0] * (m[4] * m[8] - m[5] * m[7]) -
            m[1] * (m[3] * m[8] - m[5] * m[6]) +
            m[2] * (m[3] * m[7] - m[4] * m[6]);
        if (Math.Abs(determinant) < 1e-12) throw new InvalidDataException($"singular bone rotation: determinant={determinant:R}; m={string.Join(",", m.Select(x => x.ToString("R")))}");
        return new[]
        {
            (m[4] * m[8] - m[5] * m[7]) / determinant,
            (m[2] * m[7] - m[1] * m[8]) / determinant,
            (m[1] * m[5] - m[2] * m[4]) / determinant,
            (m[5] * m[6] - m[3] * m[8]) / determinant,
            (m[0] * m[8] - m[2] * m[6]) / determinant,
            (m[2] * m[3] - m[0] * m[5]) / determinant,
            (m[3] * m[7] - m[4] * m[6]) / determinant,
            (m[1] * m[6] - m[0] * m[7]) / determinant,
            (m[0] * m[4] - m[1] * m[3]) / determinant,
        };
    }

    private static float[] Bounds(List<float[]> meshes)
    {
        var lo = new[] { float.MaxValue, float.MaxValue, float.MaxValue };
        var hi = new[] { float.MinValue, float.MinValue, float.MinValue };
        foreach (var positions in meshes)
            for (int v = 0; v < positions.Length / 3; v++)
                for (int c = 0; c < 3; c++)
                {
                    lo[c] = Math.Min(lo[c], positions[v * 3 + c]);
                    hi[c] = Math.Max(hi[c], positions[v * 3 + c]);
                }
        return new[] { hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2] };
    }

    private static double Percentile50Norm(float[] positions)
    {
        var norms = new double[positions.Length / 3];
        for (int i = 0; i < norms.Length; i++)
        {
            double x = positions[i * 3], y = positions[i * 3 + 1], z = positions[i * 3 + 2];
            norms[i] = Math.Sqrt(x * x + y * y + z * z);
        }
        Array.Sort(norms);
        return norms.Length == 0 ? 0 : norms[norms.Length / 2];
    }
}