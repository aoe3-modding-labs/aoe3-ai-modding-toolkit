// granny_anim_split_dotnet: split a self-contained death GR2 (model + animation
// in one file) into the official village-style pair:
//   1) deathanime GR2  - animation only (no models/meshes/skeletons)
//   2) deathmodel GR2  - model only (no animations/track groups)
// Write path mirrors granny_anim_merge_dotnet (proven against granny2.dll x86).
//
// Usage: granny_anim_split_dotnet <death.gr2> <out_animonly.gr2> <out_modelonly.gr2>

using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;

internal static class Program
{
    private const string GrannyDll = "granny2.dll";
    private const int GrannyStandardSectionCount = 8;

    [StructLayout(LayoutKind.Sequential)]
    private struct Variant
    {
        public IntPtr Type;
        public IntPtr Object;
    }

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

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern IntPtr GrannyReadEntireFile(string fileName);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyGetFileInfo(IntPtr file);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyGetDataTreeFromFile(IntPtr file, out Variant dataTree);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern uint GrannyGetFileTypeTag(IntPtr file);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyFreeFile(IntPtr file);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyBeginFileDataTreeWriting(
        IntPtr rootObjectType,
        IntPtr rootObject,
        int defaultTypeSectionIndex,
        int defaultObjectSectionIndex);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern bool GrannyWriteDataTreeToFile(
        IntPtr writer,
        uint fileTypeTag,
        IntPtr platformMagicValue,
        string fileName,
        int fileSectionCount);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyEndFileDataTreeWriting(IntPtr writer);

    [DllImport("kernel32.dll", CharSet = CharSet.Ansi, SetLastError = true)]
    private static extern IntPtr GetModuleHandle(string moduleName);

    [DllImport("kernel32.dll", CharSet = CharSet.Ansi)]
    private static extern IntPtr GetProcAddress(IntPtr module, string procedureName);

    private static IntPtr GetThisPlatformMagicValue()
    {
        IntPtr module = GetModuleHandle(GrannyDll);
        if (module == IntPtr.Zero)
            throw new InvalidOperationException("granny2.dll is not loaded.");
        IntPtr exportedVariable = GetProcAddress(module, "GrannyGRNFileMV_ThisPlatform");
        if (exportedVariable == IntPtr.Zero)
            throw new EntryPointNotFoundException("GrannyGRNFileMV_ThisPlatform");
        IntPtr value = Marshal.ReadIntPtr(exportedVariable);
        if (value == IntPtr.Zero)
            throw new InvalidDataException("GrannyGRNFileMV_ThisPlatform is null.");
        return value;
    }

    private static void WriteVariant(string sourcePath, string outputPath, bool keepModel, bool keepAnim)
    {
        IntPtr file = GrannyReadEntireFile(sourcePath);
        if (file == IntPtr.Zero) throw new InvalidDataException($"GrannyReadEntireFile failed: {sourcePath}");
        try
        {
            IntPtr infoAddress = GrannyGetFileInfo(file);
            var info = Marshal.PtrToStructure<FileInfo>(infoAddress);

            if (!keepModel)
            {
                info.TextureCount = 0; info.Textures = IntPtr.Zero;
                info.MaterialCount = 0; info.Materials = IntPtr.Zero;
                info.SkeletonCount = 0; info.Skeletons = IntPtr.Zero;
                info.VertexDataCount = 0; info.VertexDatas = IntPtr.Zero;
                info.TriTopologyCount = 0; info.TriTopologies = IntPtr.Zero;
                info.MeshCount = 0; info.Meshes = IntPtr.Zero;
                info.ModelCount = 0; info.Models = IntPtr.Zero;
            }
            if (!keepAnim)
            {
                info.TrackGroupCount = 0; info.TrackGroups = IntPtr.Zero;
                info.AnimationCount = 0; info.Animations = IntPtr.Zero;
            }
            Marshal.StructureToPtr(info, infoAddress, false);

            GrannyGetDataTreeFromFile(file, out Variant root);
            if (root.Type == IntPtr.Zero || root.Object == IntPtr.Zero)
                throw new InvalidDataException("Data tree has a null root.");

            uint fileTypeTag = GrannyGetFileTypeTag(file);
            IntPtr magic = GetThisPlatformMagicValue();
            IntPtr writer = GrannyBeginFileDataTreeWriting(root.Type, root.Object, 0, 0);
            if (writer == IntPtr.Zero) throw new InvalidOperationException("GrannyBeginFileDataTreeWriting failed.");
            bool wrote;
            try
            {
                wrote = GrannyWriteDataTreeToFile(writer, fileTypeTag, magic, outputPath, GrannyStandardSectionCount);
            }
            finally
            {
                GrannyEndFileDataTreeWriting(writer);
            }
            if (!wrote || !File.Exists(outputPath))
                throw new IOException($"GrannyWriteDataTreeToFile failed: {outputPath}");

            string magicHex = Convert.ToHexString(File.ReadAllBytes(outputPath).Take(4).ToArray());
            if (magicHex != "29DE6CC0")
                throw new InvalidDataException($"Unexpected GR2 magic in {outputPath}: {magicHex}");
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
            Console.Error.WriteLine("Run as x86; the compatible Granny runtime is 32-bit.");
            return 2;
        }
        if (args.Length != 3)
        {
            Console.Error.WriteLine("Usage: granny_anim_split_dotnet <death.gr2> <out_animonly.gr2> <out_modelonly.gr2>");
            return 1;
        }

        string deathPath = Path.GetFullPath(args[0]);
        string animOutPath = Path.GetFullPath(args[1]);
        string modelOutPath = Path.GetFullPath(args[2]);
        foreach (string p in new[] { animOutPath, modelOutPath })
        {
            if (File.Exists(p)) throw new IOException($"Output already exists: {p}");
            Directory.CreateDirectory(Path.GetDirectoryName(p)!);
        }

        WriteVariant(deathPath, animOutPath, keepModel: false, keepAnim: true);
        WriteVariant(deathPath, modelOutPath, keepModel: true, keepAnim: false);

        Console.WriteLine(JsonSerializer.Serialize(new
        {
            source = deathPath,
            anim_only = animOutPath,
            anim_only_bytes = new System.IO.FileInfo(animOutPath).Length,
            anim_only_sha256 = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(animOutPath))),
            model_only = modelOutPath,
            model_only_bytes = new System.IO.FileInfo(modelOutPath).Length,
            model_only_sha256 = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(modelOutPath))),
            result = "OK",
        }, new JsonSerializerOptions { WriteIndented = true }));
        return 0;
    }
}
