using System.Globalization;
using System.Runtime.InteropServices;

internal static class Program
{
    private const string GrannyDll = "granny2.dll";

    [StructLayout(LayoutKind.Sequential)] private struct Variant { public IntPtr Type, Object; }
    [StructLayout(LayoutKind.Sequential)] private struct Transform
    {
        public int Flags;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 3)] public float[] Position;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 4)] public float[] Orientation;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 9)] public float[] ScaleShear;
    }
    [StructLayout(LayoutKind.Sequential)] private struct Bone
    {
        public IntPtr Name;
        public int ParentIndex;
        public Transform LocalTransform;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 16)] public float[] InverseWorld4x4;
        public float LODError;
        public Variant ExtendedData;
    }
    [StructLayout(LayoutKind.Sequential)] private struct FileInfo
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

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern IntPtr GrannyReadEntireFile(string fileName);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern IntPtr GrannyGetFileInfo(IntPtr file);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern IntPtr GrannyGetFileInfoType();
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern int GrannyWriteDataTreeToFile(string fileName, IntPtr type, IntPtr obj, int fileTypeTag, int compress);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyBeginFileDataTreeWriting(IntPtr rootObjectTypeDefinition, IntPtr rootObject, int defaultTypeSectionIndex, int defaultObjectSectionIndex);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyPreserveObjectFileSections(IntPtr writer, IntPtr sourceFile);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyEndFileDataTreeWriting(IntPtr writer);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi, EntryPoint = "GrannyWriteDataTreeToFile")]
    [return: MarshalAs(UnmanagedType.I1)]
    private static extern bool GrannyWriteDataTreeToFileProper(IntPtr writer, uint fileTypeTag, IntPtr platformMagicValue, string fileName, int fileSectionCount);
    [DllImport("kernel32", SetLastError = true, CharSet = CharSet.Ansi)]
    private static extern IntPtr LoadLibrary(string lpFileName);
    [DllImport("kernel32", CharSet = CharSet.Ansi)]
    private static extern IntPtr GetProcAddress(IntPtr hModule, string procName);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyFreeFile(IntPtr file);

    private static string S(IntPtr p) => p == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(p) ?? "";

    private static readonly Dictionary<string, string> ExplicitMap =
        new(StringComparer.Ordinal);
    private static string Preset = "none";

    internal static string MapName(string name, IReadOnlyDictionary<string, string> explicitMap, string preset)
    {
        if (explicitMap.TryGetValue(name, out var mapped)) return mapped;
        if (preset == "bip01space")
        {
            if (name.StartsWith("Bip01_")) return name.Replace('_', ' ');
            return name;
        }
        if (preset == "pikeman")
        {
            if (name == "Bip01") return "Pikeman";
            if (name.StartsWith("Bip01_")) return "Pikeman_" + name.Substring(6);
        }
        return name;
    }

    internal static Dictionary<string, string> ParseMap(string spec)
    {
        var map = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var pair in spec.Split(',', StringSplitOptions.RemoveEmptyEntries))
        {
            int eq = pair.IndexOf('=');
            if (eq <= 0 || eq == pair.Length - 1)
            {
                throw new FormatException($"bad mapping '{pair}' (expected old=new)");
            }
            string from = pair.Substring(0, eq).Trim();
            string to = pair.Substring(eq + 1).Trim();
            if (from.Length == 0 || to.Length == 0)
            {
                throw new FormatException($"bad mapping '{pair}' (empty name)");
            }
            if (map.ContainsKey(from))
            {
                throw new FormatException($"duplicate mapping for '{from}'");
            }
            map[from] = to;
        }
        if (map.Count == 0) throw new FormatException("no mappings in --map");
        return map;
    }

    private static int Main(string[] args)
    {
        if (IntPtr.Size != 4)
        {
            Console.Error.WriteLine("ERROR: run as x86; the compatible Granny runtime is 32-bit.");
            return 2;
        }
        if (args.Length < 2)
        {
            Console.Error.WriteLine("usage: gr2_bone_rename_dotnet <in.gr2> <out.gr2> [--map old=new,...] [--preset pikeman|bip01space] [--tag int] [--probe]");
            return 1;
        }
        string src = args[0], dst = args[1];
        uint tag = 0;
        bool tagSet = false;
        bool probe = false;
        for (int i = 2; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--map":
                    if (i + 1 >= args.Length) { Console.Error.WriteLine("ERROR: --map needs old=new,..."); return 1; }
                    try
                    {
                        foreach (var pair in ParseMap(args[++i])) ExplicitMap[pair.Key] = pair.Value;
                    }
                    catch (FormatException error)
                    {
                        Console.Error.WriteLine($"ERROR: {error.Message}");
                        return 1;
                    }
                    break;
                case "--preset":
                    if (i + 1 >= args.Length) { Console.Error.WriteLine("ERROR: --preset needs a name"); return 1; }
                    Preset = args[++i];
                    if (Preset != "pikeman" && Preset != "bip01space") { Console.Error.WriteLine($"ERROR: unknown preset '{Preset}'"); return 1; }
                    break;
                case "--tag":
                    if (i + 1 >= args.Length) { Console.Error.WriteLine("ERROR: --tag needs an integer"); return 1; }
                    if (!uint.TryParse(args[++i], NumberStyles.Integer, CultureInfo.InvariantCulture, out tag)) { Console.Error.WriteLine($"ERROR: invalid --tag '{args[i]}'"); return 1; }
                    tagSet = true;
                    break;
                case "--probe":
                    probe = true;
                    break;
                default:
                    Console.Error.WriteLine($"ERROR: unknown argument '{args[i]}'");
                    return 1;
            }
        }
        if (ExplicitMap.Count == 0 && Preset == "none" && !probe)
        {
            Console.Error.WriteLine("ERROR: nothing to do; pass --map and/or --preset, or --probe");
            return 1;
        }
        if (!File.Exists(src))
        {
            Console.Error.WriteLine($"ERROR: input not found: {src}");
            return 3;
        }
        if (!probe && File.Exists(dst))
        {
            Console.Error.WriteLine($"ERROR: output exists: {dst}");
            return 3;
        }
        if (!tagSet)
        {
            var head = File.ReadAllBytes(src);
            if (head.Length < 0x48) { Console.Error.WriteLine("ERROR: file too short for GR2 header"); return 3; }
            tag = BitConverter.ToUInt32(head, 0x44);
        }
        Console.WriteLine($"tag=0x{tag:X8}");

        IntPtr file = GrannyReadEntireFile(src);
        if (file == IntPtr.Zero) { Console.Error.WriteLine("ERROR: read failed"); return 3; }
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            Console.WriteLine($"skeletons={info.SkeletonCount} meshes={info.MeshCount} models={info.ModelCount} anims={info.AnimationCount}");
            int renamed = 0;
            if (!probe)
            {
                for (int si = 0; si < info.SkeletonCount; si++)
                {
                IntPtr skel = Marshal.ReadIntPtr(info.Skeletons, si * IntPtr.Size);
                string skelName = S(Marshal.ReadIntPtr(skel, 0));
                int boneCount = Marshal.ReadInt32(skel, 4);
                IntPtr bones = Marshal.ReadIntPtr(skel, 8);
                string mappedSkel = MapName(skelName, ExplicitMap, Preset);
                if (mappedSkel != skelName)
                {
                    Marshal.WriteIntPtr(skel, 0, Marshal.StringToHGlobalAnsi(mappedSkel));
                    Console.WriteLine($"skeleton[{si}]: {skelName} -> {mappedSkel}");
                    renamed++;
                }
                int boneSize = Marshal.SizeOf<Bone>();
                for (int bi = 0; bi < boneCount; bi++)
                {
                    IntPtr bone = IntPtr.Add(bones, bi * boneSize);
                    string name = S(Marshal.ReadIntPtr(bone, 0));
                    string mapped = MapName(name, ExplicitMap, Preset);
                    if (mapped != name)
                    {
                        Marshal.WriteIntPtr(bone, 0, Marshal.StringToHGlobalAnsi(mapped));
                        Console.WriteLine($"  bone[{bi}]: {name} -> {mapped}");
                        renamed++;
                    }
                }
                }
                for (int mi = 0; mi < info.ModelCount; mi++)
                {
                    IntPtr model = Marshal.ReadIntPtr(info.Models, mi * IntPtr.Size);
                    string mname = S(Marshal.ReadIntPtr(model, 0));
                    string mmapped = MapName(mname, ExplicitMap, Preset);
                    if (mmapped != mname)
                    {
                        Marshal.WriteIntPtr(model, 0, Marshal.StringToHGlobalAnsi(mmapped));
                        Console.WriteLine($"model[{mi}]: {mname} -> {mmapped}");
                        renamed++;
                    }
                }
            }
            Console.WriteLine($"renamed={renamed}");
            if (probe) return 0;
            IntPtr type = GrannyGetFileInfoType();
            int sectionCount = Marshal.ReadInt32(file, 12);
            IntPtr grannyLib = LoadLibrary("granny2.dll");
            IntPtr magic = Marshal.ReadIntPtr(GetProcAddress(grannyLib, "GrannyGRNFileMV_32Bit_LittleEndian"));
            Console.WriteLine($"type={type:X} sections={sectionCount} magic={magic:X} tag={tag}");
            IntPtr writer = GrannyBeginFileDataTreeWriting(type, GrannyGetFileInfo(file), 0, 0);
            Console.WriteLine($"writer={writer:X}");
            if (writer == IntPtr.Zero) { Console.WriteLine("ERROR: begin writing failed"); return 4; }
            GrannyPreserveObjectFileSections(writer, file);
            bool ok = GrannyWriteDataTreeToFileProper(writer, (uint)tag, magic, dst, sectionCount);
            GrannyEndFileDataTreeWriting(writer);
            Console.WriteLine(ok ? $"wrote {dst}" : "ERROR: write failed");
            return ok ? 0 : 3;
        }
        finally
        {
            GrannyFreeFile(file);
        }
    }
}
