// granny_anim_merge_dotnet: merge the animation payload of one GR2 into
// another GR2's model/skeleton/mesh content, producing a self-contained
// death GR2 (Hwaseong-proven pattern: model + animation in ONE file, so the
// animfile can reference it as both GrannyModel and GrannyAnim with no
// engine sibling-pairing inference).
//
// Usage: granny_anim_merge_dotnet <model.gr2> <anim.gr2> <output.gr2>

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

    // Verified against the graft tool: the magic value lives in an exported
    // variable, not a function.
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

    private static int Main(string[] args)
    {
        if (IntPtr.Size != 4)
        {
            Console.Error.WriteLine("Run as x86; the compatible Granny runtime is 32-bit.");
            return 2;
        }
        if (args.Length != 3)
        {
            Console.Error.WriteLine("Usage: granny_anim_merge_dotnet <model.gr2> <anim.gr2> <output.gr2>");
            return 1;
        }

        string modelPath = Path.GetFullPath(args[0]);
        string animPath = Path.GetFullPath(args[1]);
        string outputPath = Path.GetFullPath(args[2]);
        if (File.Exists(outputPath)) throw new IOException($"Output already exists: {outputPath}");
        Directory.CreateDirectory(Path.GetDirectoryName(outputPath)!);

        IntPtr modelFile = GrannyReadEntireFile(modelPath);
        if (modelFile == IntPtr.Zero) throw new InvalidDataException("GrannyReadEntireFile failed for model.");
        IntPtr animFile = GrannyReadEntireFile(animPath);
        if (animFile == IntPtr.Zero)
        {
            GrannyFreeFile(modelFile);
            throw new InvalidDataException("GrannyReadEntireFile failed for anim.");
        }

        try
        {
            IntPtr modelInfoAddress = GrannyGetFileInfo(modelFile);
            IntPtr animInfoAddress = GrannyGetFileInfo(animFile);
            var modelInfo = Marshal.PtrToStructure<FileInfo>(modelInfoAddress);
            var animInfo = Marshal.PtrToStructure<FileInfo>(animInfoAddress);

            if (modelInfo.ModelCount != 1 || modelInfo.MeshCount == 0)
                throw new InvalidDataException($"Model file must have one model and meshes: {modelInfo.ModelCount}/{modelInfo.MeshCount}");
            if (animInfo.AnimationCount != 1 || animInfo.TrackGroupCount != 1)
                throw new InvalidDataException($"Anim file must have exactly one animation + track group: {animInfo.AnimationCount}/{animInfo.TrackGroupCount}");
            if (modelInfo.AnimationCount != 0 && modelInfo.TrackGroupCount != 0)
                throw new InvalidDataException("Model file already carries a non-empty animation.");

            // The animation's tracks bind to skeleton bones by name; both files
            // come from the same donor family so the type databases match.
            modelInfo.TrackGroupCount = animInfo.TrackGroupCount;
            modelInfo.TrackGroups = animInfo.TrackGroups;
            modelInfo.AnimationCount = animInfo.AnimationCount;
            modelInfo.Animations = animInfo.Animations;
            Marshal.StructureToPtr(modelInfo, modelInfoAddress, false);

            GrannyGetDataTreeFromFile(modelFile, out Variant root);
            if (root.Type == IntPtr.Zero || root.Object == IntPtr.Zero)
                throw new InvalidDataException("Model data tree has a null root.");

            uint fileTypeTag = GrannyGetFileTypeTag(modelFile);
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
                throw new IOException("GrannyWriteDataTreeToFile failed.");

            byte[] magicBytes = File.ReadAllBytes(outputPath).Take(4).ToArray();
            string magicHex = Convert.ToHexString(magicBytes);
            if (magicHex != "29DE6CC0")
                throw new InvalidDataException($"Unexpected GR2 magic: {magicHex}");

            Console.WriteLine(JsonSerializer.Serialize(new
            {
                model = modelPath,
                anim = animPath,
                output = outputPath,
                output_bytes = new System.IO.FileInfo(outputPath).Length,
                output_sha256 = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(outputPath))),
                merged_track_groups = animInfo.TrackGroupCount,
                merged_animations = animInfo.AnimationCount,
                result = "OK",
            }, new JsonSerializerOptions { WriteIndented = true }));
            return 0;
        }
        finally
        {
            GrannyFreeFile(animFile);
            GrannyFreeFile(modelFile);
        }
    }
}
