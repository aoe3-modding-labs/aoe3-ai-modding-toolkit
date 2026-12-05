using System.Globalization;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;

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

    private sealed record RootExpectation(
        int Skeleton, int Bone, string Name, float[] ScaleShear, float[] Position);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern IntPtr GrannyReadEntireFile(string fileName);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern IntPtr GrannyGetFileInfo(IntPtr file);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern IntPtr GrannyGetFileInfoType();
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern IntPtr GrannyBeginFileDataTreeWriting(IntPtr rootObjectTypeDefinition, IntPtr rootObject, int defaultTypeSectionIndex, int defaultObjectSectionIndex);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyPreserveObjectFileSections(IntPtr writer, IntPtr sourceFile);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyEndFileDataTreeWriting(IntPtr writer);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi, EntryPoint = "GrannyWriteDataTreeToFile")]
    [return: MarshalAs(UnmanagedType.I1)]
    private static extern bool GrannyWriteDataTreeToFileProper(IntPtr writer, uint fileTypeTag, IntPtr platformMagicValue, string fileName, int fileSectionCount);
    [DllImport("kernel32", SetLastError = true, CharSet = CharSet.Ansi)]
    private static extern IntPtr LoadLibrary(string lpFileName);
    [DllImport("kernel32", CharSet = CharSet.Ansi)]
    private static extern IntPtr GetProcAddress(IntPtr hModule, string procName);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyFreeFile(IntPtr file);

    private static string S(IntPtr p) => p == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(p) ?? "";
    private static string Sha(string path) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path)));

    private static float[] ScaleInverseWorld(float[] matrix, float sx, float sy, float sz)
    {
        if (matrix.Length != 16) throw new InvalidDataException("inverse world matrix needs 16 floats");
        var result = (float[])matrix.Clone();
        for (int c = 0; c < 4; c++)
        {
            result[0 * 4 + c] /= sx;
            result[1 * 4 + c] /= sy;
            result[2 * 4 + c] /= sz;
        }
        return result;
    }

    private static float[] ScaleBoneShear(float[] shear, float sx, float sy, float sz)
    {
        if (shear.Length != 9) throw new InvalidDataException("bone scale/shear needs 9 floats");
        var result = (float[])shear.Clone();
        for (int c = 0; c < 3; c++)
        {
            result[0 * 3 + c] *= sx;
            result[1 * 3 + c] *= sy;
            result[2 * 3 + c] *= sz;
        }
        return result;
    }

    private static void VerifyOutput(string path, int skeletonCount, int meshCount, int modelCount,
        IReadOnlyList<RootExpectation> roots)
    {
        IntPtr check = GrannyReadEntireFile(path);
        if (check == IntPtr.Zero) throw new InvalidDataException("verification reread failed");
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(check));
            if (info.SkeletonCount != skeletonCount || info.MeshCount != meshCount || info.ModelCount != modelCount)
            {
                throw new InvalidDataException("outer counts changed");
            }
            int boneSize = Marshal.SizeOf<Bone>();
            foreach (var root in roots)
            {
                IntPtr skel = Marshal.ReadIntPtr(info.Skeletons, root.Skeleton * IntPtr.Size);
                int boneCount = Marshal.ReadInt32(skel, 4);
                if (root.Bone >= boneCount) throw new InvalidDataException($"root bone {root.Name} disappeared");
                IntPtr boneAddr = IntPtr.Add(Marshal.ReadIntPtr(skel, 8), root.Bone * boneSize);
                var bone = Marshal.PtrToStructure<Bone>(boneAddr);
                if (S(bone.Name) != root.Name) throw new InvalidDataException($"root bone order changed: {root.Name}");
                for (int c = 0; c < 9; c++)
                {
                    if (Math.Abs(bone.LocalTransform.ScaleShear[c] - root.ScaleShear[c]) > 1e-5f)
                        throw new InvalidDataException($"root bone {root.Name}: scale/shear round-trip failed");
                }
                for (int c = 0; c < 3; c++)
                {
                    if (Math.Abs(bone.LocalTransform.Position[c] - root.Position[c]) > 1e-5f)
                        throw new InvalidDataException($"root bone {root.Name}: position round-trip failed");
                }
            }
        }
        finally
        {
            GrannyFreeFile(check);
        }
    }

    private static int Main(string[] args)
    {
        if (IntPtr.Size != 4)
        {
            Console.Error.WriteLine("Run as x86; the compatible Granny runtime is 32-bit.");
            return 1;
        }
        if (args.Length is < 6 or > 7)
        {
            Console.Error.WriteLine("usage: gr2_scale <in.gr2> <out.gr2> <gr2tag-int> <sx> <sy> <sz> [dy]");
            return 1;
        }

        string src, dst;
        int tag;
        float sx, sy, sz, dy;
        try
        {
            src = Path.GetFullPath(args[0]);
            dst = Path.GetFullPath(args[1]);
            tag = (int)uint.Parse(args[2], NumberStyles.Integer, CultureInfo.InvariantCulture);
            sx = float.Parse(args[3], NumberStyles.Float, CultureInfo.InvariantCulture);
            sy = float.Parse(args[4], NumberStyles.Float, CultureInfo.InvariantCulture);
            sz = float.Parse(args[5], NumberStyles.Float, CultureInfo.InvariantCulture);
            dy = args.Length > 6 ? float.Parse(args[6], NumberStyles.Float, CultureInfo.InvariantCulture) : 0f;
        }
        catch (Exception ex) when (ex is FormatException or OverflowException or ArgumentException)
        {
            Console.Error.WriteLine($"ERROR: invalid argument: {ex.Message}");
            return 6;
        }
        if (!float.IsFinite(sx) || !float.IsFinite(sy) || !float.IsFinite(sz) || !float.IsFinite(dy)
            || sx == 0f || sy == 0f || sz == 0f)
        {
            Console.Error.WriteLine("ERROR: scale factors must be finite and non-zero");
            return 6;
        }
        if (string.Equals(src, dst, StringComparison.OrdinalIgnoreCase))
        {
            Console.Error.WriteLine("ERROR: input and output must be different files");
            return 6;
        }
        if (File.Exists(dst) || Directory.Exists(dst))
        {
            Console.Error.WriteLine($"ERROR: refusing to overwrite existing output: {dst}");
            return 6;
        }
        if (!File.Exists(src))
        {
            Console.Error.WriteLine($"ERROR: input not found: {src}");
            return 2;
        }
        Directory.CreateDirectory(Path.GetDirectoryName(dst)!);

        int skeletonCount = 0, meshCount = 0, modelCount = 0;
        var roots = new List<RootExpectation>();
        IntPtr file = GrannyReadEntireFile(src);
        if (file == IntPtr.Zero)
        {
            Console.Error.WriteLine($"ERROR: read failed: {src}");
            return 2;
        }
        try
        {
            IntPtr infoAddr = GrannyGetFileInfo(file);
            if (infoAddr == IntPtr.Zero)
            {
                Console.Error.WriteLine("ERROR: GrannyGetFileInfo failed");
                return 2;
            }
            var info = Marshal.PtrToStructure<FileInfo>(infoAddr);
            skeletonCount = info.SkeletonCount;
            meshCount = info.MeshCount;
            modelCount = info.ModelCount;
            Console.WriteLine($"skeletons={skeletonCount} meshes={meshCount} models={modelCount}");
            int scaled = 0;
            int boneSize = Marshal.SizeOf<Bone>();
            for (int si = 0; si < info.SkeletonCount; si++)
            {
                IntPtr skel = Marshal.ReadIntPtr(info.Skeletons, si * IntPtr.Size);
                int boneCount = Marshal.ReadInt32(skel, 4);
                IntPtr bones = Marshal.ReadIntPtr(skel, 8);
                for (int bi = 0; bi < boneCount; bi++)
                {
                    IntPtr boneAddr = IntPtr.Add(bones, bi * boneSize);
                    var bone = Marshal.PtrToStructure<Bone>(boneAddr);
                    // The engine binds meshes via the stored rest-pose InverseWorld4x4, so it
                    // must be recomputed alongside the local scale: newIW = S^-1 * oldIW,
                    // i.e. divide rows 0/1/2 by sx/sy/sz (row 3 = translation, untouched).
                    bone.InverseWorld4x4 = ScaleInverseWorld(bone.InverseWorld4x4, sx, sy, sz);
                    if (bone.ParentIndex != -1)
                    {
                        Marshal.StructureToPtr(bone, boneAddr, false);
                        continue;
                    }
                    string name = S(bone.Name);
                    Console.WriteLine($"root bone[{bi}] {name}: scale {string.Join(",", bone.LocalTransform.ScaleShear)} pos {string.Join(",", bone.LocalTransform.Position)}");
                    var ss = ScaleBoneShear(bone.LocalTransform.ScaleShear, sx, sy, sz);
                    bone.LocalTransform.ScaleShear = ss;
                    bone.LocalTransform.Position[1] += dy;
                    Marshal.StructureToPtr(bone, boneAddr, false);
                    Console.WriteLine($"  -> scaled: scale {string.Join(",", ss)} pos {string.Join(",", bone.LocalTransform.Position)}");
                    roots.Add(new RootExpectation(si, bi, name, (float[])ss.Clone(),
                        (float[])bone.LocalTransform.Position.Clone()));
                    scaled++;
                }
            }
            Console.WriteLine($"scaled roots={scaled}");
            if (scaled == 0)
            {
                Console.Error.WriteLine("ERROR: no root bone found");
                return 5;
            }

            IntPtr type = GrannyGetFileInfoType();
            int sectionCount = Marshal.ReadInt32(file, 12);
            IntPtr grannyLib = LoadLibrary(GrannyDll);
            if (grannyLib == IntPtr.Zero) throw new DllNotFoundException($"cannot load {GrannyDll}");
            IntPtr magicAddress = GetProcAddress(grannyLib, "GrannyGRNFileMV_32Bit_LittleEndian");
            if (magicAddress == IntPtr.Zero) throw new EntryPointNotFoundException("GrannyGRNFileMV_32Bit_LittleEndian");
            IntPtr magic = Marshal.ReadIntPtr(magicAddress);
            IntPtr writer = GrannyBeginFileDataTreeWriting(type, GrannyGetFileInfo(file), 0, 0);
            if (writer == IntPtr.Zero)
            {
                Console.Error.WriteLine("ERROR: begin writing failed");
                return 4;
            }
            GrannyPreserveObjectFileSections(writer, file);
            bool ok = GrannyWriteDataTreeToFileProper(writer, (uint)tag, magic, dst, sectionCount);
            GrannyEndFileDataTreeWriting(writer);
            if (!ok || !File.Exists(dst) || new System.IO.FileInfo(dst).Length == 0)
            {
                Console.Error.WriteLine("ERROR: write failed");
                return 3;
            }
        }
        finally
        {
            GrannyFreeFile(file);
        }

        VerifyOutput(dst, skeletonCount, meshCount, modelCount, roots);
        var report = new
        {
            source = src,
            source_sha256 = Sha(src),
            output = dst,
            output_sha256 = Sha(dst),
            tag,
            scale = new[] { sx, sy, sz },
            translate_y = dy,
            skeletons = skeletonCount,
            meshes = meshCount,
            models = modelCount,
            scaled_roots = roots.Select(root => new
            {
                skeleton = root.Skeleton,
                bone = root.Bone,
                name = root.Name,
                scale_shear = root.ScaleShear,
                position = root.Position,
            }).ToArray(),
            verified = true,
        };
        File.WriteAllText(dst + ".scale.json",
            JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        Console.WriteLine($"wrote {dst}");
        Console.WriteLine(JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        return 0;
    }
}
