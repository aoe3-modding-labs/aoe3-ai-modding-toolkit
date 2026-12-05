using System.Globalization;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;

// Scales cannon-bone position curves inside official falconet animation GR2
// clones for the heavy-cannon variant (see scripts/falconet):
//   - for every listed cannon bone, position control points are multiplied by
//     the unit scale factor (locals scale -> world paths scale, matching the
//     patched model skeleton)
//   - bone_launchpoint additionally receives the constant local offset that
//     moves it from the scaled official muzzle to the stretched muzzle; the
//     offset is read from the official and patched model GR2s, never hard-coded
//   - orientation / scale-shear curves and every non-target track are left
//     untouched (same curve pointers -> serialized identically)
//   - identity position curves (constant zero) need no rewrite
// Every output is re-read and verified by dense resampling: target-track
// positions must equal scale*source (+offset), everything else must match
// within 1e-4.  Adapted from scripts/Cheonja/tools/cheonja_anim_track_relocate.
internal static class Program
{
    private const string GrannyDll = "granny2.dll";
    private const int Sections = 8;
    private const int GroupTransformCountOffset = 12;
    private const int GroupTransformPointerOffset = 16;
    private const float PositionTolerance = 1e-4f;
    private const float OrientationTolerance = 1e-4f;
    private const float ScaleShearTolerance = 1e-4f;

    [StructLayout(LayoutKind.Sequential)]
    private struct Variant
    {
        public IntPtr Type;
        public IntPtr Object;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Curve2
    {
        public Variant CurveData;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct TransformTrack
    {
        public IntPtr Name;
        public int Flags;
        public Curve2 OrientationCurve;
        public Curve2 PositionCurve;
        public Curve2 ScaleShearCurve;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Transform
    {
        public int Flags;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 3)] public float[] Position;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 4)] public float[] Orientation;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 9)] public float[] ScaleShear;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Bone
    {
        public IntPtr Name;
        public int ParentIndex;
        public Transform LocalTransform;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 16)] public float[] InverseWorld4x4;
        public float LODError;
        public Variant ExtendedData;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Skeleton
    {
        public IntPtr Name;
        public int BoneCount;
        public IntPtr Bones;
        public int LODType;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Animation
    {
        public IntPtr Name;
        public float Duration;
        public float TimeStep;
        public float Oversampling;
        public int TrackGroupCount;
        public IntPtr TrackGroups;
        public int DefaultLoopCount;
        public int Flags;
        public Variant ExtendedData;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct FileInfo
    {
        public IntPtr ArtToolInfo;
        public IntPtr ExporterInfo;
        public IntPtr FromFileName;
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
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    [return: MarshalAs(UnmanagedType.I1)]
    private static extern bool GrannyCurveIsIdentity(IntPtr curve);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyCurveConvertToDaK32fC32f(IntPtr sourceCurve, [In] float[] identityVector);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyEvaluateCurveAtT(
        int dimension,
        [MarshalAs(UnmanagedType.I1)] bool normalize,
        [MarshalAs(UnmanagedType.I1)] bool backwardsLoop,
        IntPtr curve,
        [MarshalAs(UnmanagedType.I1)] bool forwardsLoop,
        float duration,
        float time,
        [Out] float[] result,
        [In] float[] identityVector);
    [DllImport("kernel32.dll", CharSet = CharSet.Ansi)]
    private static extern IntPtr GetModuleHandle(string name);
    [DllImport("kernel32.dll", CharSet = CharSet.Ansi)]
    private static extern IntPtr GetProcAddress(IntPtr module, string name);

    private static readonly float[] PositionIdentity = { 0f, 0f, 0f };
    private static readonly float[] OrientationIdentity = { 0f, 0f, 0f, 1f };
    private static readonly float[] ScaleShearIdentity = { 1f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 1f };

    private static IntPtr PointerAt(IntPtr array, int index) => Marshal.ReadIntPtr(array, index * IntPtr.Size);
    private static string StringAt(IntPtr pointer) => pointer == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(pointer) ?? "";
    private static string Sha256File(string path) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path)));

    private static IntPtr GrannyMagic()
    {
        IntPtr export = GetProcAddress(GetModuleHandle(GrannyDll), "GrannyGRNFileMV_ThisPlatform");
        if (export == IntPtr.Zero) throw new EntryPointNotFoundException("GrannyGRNFileMV_ThisPlatform");
        return Marshal.ReadIntPtr(export);
    }

    private static float[] ReadBoneRestPosition(string modelPath, string boneName)
    {
        IntPtr file = GrannyReadEntireFile(modelPath);
        if (file == IntPtr.Zero) throw new InvalidDataException($"cannot read {modelPath}");
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            IntPtr skeleton = PointerAt(info.Skeletons, 0);
            int boneCount = Marshal.ReadInt32(skeleton, 4);
            IntPtr bones = Marshal.ReadIntPtr(skeleton, 8);
            int stride = Marshal.SizeOf<Bone>();
            for (int i = 0; i < boneCount; i++)
            {
                var bone = Marshal.PtrToStructure<Bone>(IntPtr.Add(bones, i * stride));
                if (StringAt(bone.Name) == boneName)
                {
                    return bone.LocalTransform.Position.ToArray();
                }
            }
            throw new InvalidDataException($"bone not found in {modelPath}: {boneName}");
        }
        finally
        {
            GrannyFreeFile(file);
        }
    }

    private sealed class FloatKnotCurve
    {
        public required IntPtr CurveType;
        public required IntPtr CurveData;
        public required IntPtr Controls;
        public required int KnotCount;
    }

    private static FloatKnotCurve ConvertCurve(IntPtr curveAddress, int dimension, float[] identity, List<IntPtr> sdkOwnedCurves)
    {
        IntPtr newCurve = GrannyCurveConvertToDaK32fC32f(curveAddress, identity);
        if (newCurve == IntPtr.Zero)
        {
            throw new InvalidDataException("GrannyCurveConvertToDaK32fC32f failed");
        }
        IntPtr curveType = Marshal.ReadIntPtr(newCurve, 0);
        IntPtr curveData = Marshal.ReadIntPtr(newCurve, IntPtr.Size);
        if (curveType == IntPtr.Zero || curveData == IntPtr.Zero)
        {
            throw new InvalidDataException("decompressed curve is identity");
        }
        int knotCount = Marshal.ReadInt32(curveData, 4);
        int controlCount = Marshal.ReadInt32(curveData, 12);
        IntPtr controls = Marshal.ReadIntPtr(curveData, 16);
        if (knotCount <= 0 || controlCount != knotCount * dimension || controls == IntPtr.Zero)
        {
            throw new InvalidDataException($"unexpected curve layout: knots={knotCount} controls={controlCount} dim={dimension}");
        }
        sdkOwnedCurves.Add(newCurve);
        return new FloatKnotCurve
        {
            CurveType = curveType,
            CurveData = curveData,
            Controls = controls,
            KnotCount = knotCount,
        };
    }

    private static void RepointCurve(IntPtr curveAddress, FloatKnotCurve curve)
    {
        Marshal.WriteIntPtr(curveAddress, 0, curve.CurveType);
        Marshal.WriteIntPtr(curveAddress, IntPtr.Size, curve.CurveData);
    }

    internal static string TrackBoneName(string trackName)
    {
        int colon = trackName.LastIndexOf(':');
        return colon >= 0 ? trackName[(colon + 1)..] : trackName;
    }

    internal static string[] ParseBoneList(IEnumerable<string> lines)
    {
        return lines.Select(line => line.Trim())
            .Where(line => line.Length > 0 && !line.StartsWith("#"))
            .ToArray();
    }

    private sealed class ScaleResult
    {
        public int ScaledTracks;
        public int IdentityTracks;
        public int LaunchpointTracks;
    }

    private static ScaleResult ScaleTracksInMemory(
        FileInfo info,
        HashSet<string> targetBones,
        string launchpointBone,
        float scale,
        float[] launchpointExtra)
    {
        var result = new ScaleResult();
        int stride = Marshal.SizeOf<TransformTrack>();
        int positionOffset = Marshal.OffsetOf<TransformTrack>(nameof(TransformTrack.PositionCurve)).ToInt32();
        var sdkOwnedCurves = new List<IntPtr>();
        var seenGroups = new HashSet<IntPtr>();
        for (int ai = 0; ai < info.AnimationCount; ai++)
        {
            var animation = Marshal.PtrToStructure<Animation>(PointerAt(info.Animations, ai));
            for (int gi = 0; gi < animation.TrackGroupCount; gi++)
            {
                IntPtr group = PointerAt(animation.TrackGroups, gi);
                if (group == IntPtr.Zero || !seenGroups.Add(group)) continue;
                int trackCount = Marshal.ReadInt32(group, GroupTransformCountOffset);
                IntPtr tracks = Marshal.ReadIntPtr(group, GroupTransformPointerOffset);
                for (int ti = 0; ti < trackCount; ti++)
                {
                    IntPtr track = IntPtr.Add(tracks, ti * stride);
                    string boneName = TrackBoneName(StringAt(Marshal.ReadIntPtr(track, 0)));
                    if (!targetBones.Contains(boneName)) continue;
                    IntPtr positionCurve = IntPtr.Add(track, positionOffset);
                    if (GrannyCurveIsIdentity(positionCurve))
                    {
                        result.IdentityTracks++;
                        continue;
                    }
                    bool isLaunchpoint = boneName == launchpointBone;
                    FloatKnotCurve curve = ConvertCurve(positionCurve, 3, PositionIdentity, sdkOwnedCurves);
                    for (int knot = 0; knot < curve.KnotCount; knot++)
                    {
                        IntPtr address = IntPtr.Add(curve.Controls, knot * 3 * sizeof(float));
                        var value = new float[3];
                        Marshal.Copy(address, value, 0, 3);
                        for (int c = 0; c < 3; c++)
                        {
                            value[c] *= scale;
                            if (isLaunchpoint) value[c] += launchpointExtra[c];
                        }
                        Marshal.Copy(value, 0, address, 3);
                    }
                    RepointCurve(positionCurve, curve);
                    result.ScaledTracks++;
                    if (isLaunchpoint) result.LaunchpointTracks++;
                }
            }
        }
        return result;
    }

    private static float[] Evaluate(IntPtr curve, int dimension, bool normalize, float duration, float time, float[] identity)
    {
        var result = new float[dimension];
        GrannyEvaluateCurveAtT(dimension, normalize, false, curve, false, duration, time, result, identity);
        return result;
    }

    private static void VerifyPair(
        string sourcePath,
        string outputPath,
        HashSet<string> targetBones,
        string launchpointBone,
        float scale,
        float[] launchpointExtra)
    {
        IntPtr sourceFile = GrannyReadEntireFile(sourcePath);
        IntPtr outputFile = GrannyReadEntireFile(outputPath);
        if (sourceFile == IntPtr.Zero || outputFile == IntPtr.Zero)
        {
            throw new InvalidDataException("verification reread failed");
        }
        try
        {
            var sourceInfo = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(sourceFile));
            var outputInfo = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(outputFile));
            if (sourceInfo.AnimationCount != outputInfo.AnimationCount)
            {
                throw new InvalidDataException("animation count changed");
            }
            int stride = Marshal.SizeOf<TransformTrack>();
            int orientationOffset = Marshal.OffsetOf<TransformTrack>(nameof(TransformTrack.OrientationCurve)).ToInt32();
            int positionOffset = Marshal.OffsetOf<TransformTrack>(nameof(TransformTrack.PositionCurve)).ToInt32();
            int scaleOffset = Marshal.OffsetOf<TransformTrack>(nameof(TransformTrack.ScaleShearCurve)).ToInt32();
            float maxTargetError = 0f, maxOtherError = 0f;
            int samples = 0;
            for (int ai = 0; ai < sourceInfo.AnimationCount; ai++)
            {
                var sourceAnimation = Marshal.PtrToStructure<Animation>(PointerAt(sourceInfo.Animations, ai));
                var outputAnimation = Marshal.PtrToStructure<Animation>(PointerAt(outputInfo.Animations, ai));
                if (StringAt(sourceAnimation.Name) != StringAt(outputAnimation.Name) ||
                    sourceAnimation.Duration != outputAnimation.Duration ||
                    sourceAnimation.TrackGroupCount != outputAnimation.TrackGroupCount)
                {
                    throw new InvalidDataException("animation header changed");
                }
                for (int gi = 0; gi < sourceAnimation.TrackGroupCount; gi++)
                {
                    IntPtr sourceGroup = PointerAt(sourceAnimation.TrackGroups, gi);
                    IntPtr outputGroup = PointerAt(outputAnimation.TrackGroups, gi);
                    int sourceCount = Marshal.ReadInt32(sourceGroup, GroupTransformCountOffset);
                    int outputCount = Marshal.ReadInt32(outputGroup, GroupTransformCountOffset);
                    if (sourceCount != outputCount) throw new InvalidDataException("track count changed");
                    IntPtr sourceTracks = Marshal.ReadIntPtr(sourceGroup, GroupTransformPointerOffset);
                    IntPtr outputTracks = Marshal.ReadIntPtr(outputGroup, GroupTransformPointerOffset);
                    for (float time = 0f; time <= sourceAnimation.Duration + 1e-6f; time += 0.05f)
                    {
                        float t = Math.Min(time, sourceAnimation.Duration);
                        for (int ti = 0; ti < sourceCount; ti++)
                        {
                            IntPtr sourceTrack = IntPtr.Add(sourceTracks, ti * stride);
                            IntPtr outputTrack = IntPtr.Add(outputTracks, ti * stride);
                            string trackName = StringAt(Marshal.ReadIntPtr(sourceTrack, 0));
                            if (trackName != StringAt(Marshal.ReadIntPtr(outputTrack, 0)))
                            {
                                throw new InvalidDataException("track order changed");
                            }
                            string boneName = TrackBoneName(trackName);
                            bool isTarget = targetBones.Contains(boneName);
                            bool isLaunchpoint = boneName == launchpointBone;
                            float[] srcPos = Evaluate(IntPtr.Add(sourceTrack, positionOffset), 3, false, sourceAnimation.Duration, t, PositionIdentity);
                            float[] outPos = Evaluate(IntPtr.Add(outputTrack, positionOffset), 3, false, outputAnimation.Duration, t, PositionIdentity);
                            float[] srcOri = Evaluate(IntPtr.Add(sourceTrack, orientationOffset), 4, true, sourceAnimation.Duration, t, OrientationIdentity);
                            float[] outOri = Evaluate(IntPtr.Add(outputTrack, orientationOffset), 4, true, outputAnimation.Duration, t, OrientationIdentity);
                            float[] srcScale = Evaluate(IntPtr.Add(sourceTrack, scaleOffset), 9, false, sourceAnimation.Duration, t, ScaleShearIdentity);
                            float[] outScale = Evaluate(IntPtr.Add(outputTrack, scaleOffset), 9, false, outputAnimation.Duration, t, ScaleShearIdentity);
                            samples++;
                            for (int c = 0; c < 3; c++)
                            {
                                float expected = srcPos[c] * (isTarget ? scale : 1f) + (isLaunchpoint ? launchpointExtra[c] : 0f);
                                float error = Math.Abs(outPos[c] - expected);
                                if (isTarget) maxTargetError = Math.Max(maxTargetError, error);
                                else maxOtherError = Math.Max(maxOtherError, error);
                            }
                            float dot = 0f;
                            for (int c = 0; c < 4; c++) dot += srcOri[c] * outOri[c];
                            float sign = dot < 0f ? -1f : 1f;
                            for (int c = 0; c < 4; c++)
                            {
                                maxOtherError = Math.Max(maxOtherError, Math.Abs(outOri[c] - sign * srcOri[c]));
                            }
                            for (int c = 0; c < 9; c++)
                            {
                                maxOtherError = Math.Max(maxOtherError, Math.Abs(outScale[c] - srcScale[c]));
                            }
                        }
                    }
                }
            }
            Console.Error.WriteLine($"verify: samples={samples} maxTargetPosError={maxTargetError:0.######} maxOtherError={maxOtherError:0.######}");
            if (maxTargetError > PositionTolerance || maxOtherError > OrientationTolerance)
            {
                throw new InvalidDataException($"verification failed: target={maxTargetError} other={maxOtherError}");
            }
        }
        finally
        {
            GrannyFreeFile(sourceFile);
            GrannyFreeFile(outputFile);
        }
    }

    private static int Main(string[] args)
    {
        if (IntPtr.Size != 4)
        {
            Console.Error.WriteLine("ERROR: run as x86; the compatible Granny runtime is 32-bit.");
            return 2;
        }
        if (args.Length != 6)
        {
            Console.Error.WriteLine("usage: source_anim.gr2 official_model.gr2 patched_model.gr2 scale bones.csv output.gr2 (x86)");
            return 1;
        }
        string source = Path.GetFullPath(args[0]);
        string officialModel = Path.GetFullPath(args[1]);
        string patchedModel = Path.GetFullPath(args[2]);
        string boneListPath = Path.GetFullPath(args[4]);
        if (!float.TryParse(args[3], NumberStyles.Float, CultureInfo.InvariantCulture, out float scale) || !float.IsFinite(scale) || scale == 0f)
        {
            Console.Error.WriteLine($"ERROR: invalid scale '{args[3]}' (expected a non-zero finite number)");
            return 1;
        }
        foreach (string path in new[] { source, officialModel, patchedModel, boneListPath })
        {
            if (!File.Exists(path))
            {
                Console.Error.WriteLine($"ERROR: input not found: {path}");
                return 3;
            }
        }
        string output = Path.GetFullPath(args[5]);
        if (File.Exists(output))
        {
            Console.Error.WriteLine($"ERROR: output exists: {output}");
            return 3;
        }
        string[] boneList = ParseBoneList(File.ReadAllLines(boneListPath));
        Directory.CreateDirectory(Path.GetDirectoryName(output)!);

        const string launchpointBone = "bone_launchpoint";
        var targetBones = new HashSet<string>(boneList) { launchpointBone };
        float[] officialRest = ReadBoneRestPosition(officialModel, launchpointBone);
        float[] patchedRest = ReadBoneRestPosition(patchedModel, launchpointBone);
        var launchpointExtra = new float[3];
        for (int c = 0; c < 3; c++)
        {
            launchpointExtra[c] = patchedRest[c] - scale * officialRest[c];
        }
        Console.Error.WriteLine($"launchpoint: official=({string.Join(",", officialRest.Select(v => v.ToString("0.######", CultureInfo.InvariantCulture)))}) " +
                                $"extra=({string.Join(",", launchpointExtra.Select(v => v.ToString("0.######", CultureInfo.InvariantCulture)))})");

        IntPtr file = GrannyReadEntireFile(source);
        if (file == IntPtr.Zero) throw new InvalidDataException("GrannyReadEntireFile failed");
        ScaleResult result;
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            result = ScaleTracksInMemory(info, targetBones, launchpointBone, scale, launchpointExtra);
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

        if (result.ScaledTracks > 0)
        {
            VerifyPair(source, output, targetBones, launchpointBone, scale, launchpointExtra);
        }
        else
        {
            Console.Error.WriteLine("verify: no target tracks present; nothing scaled");
        }
        var report = new
        {
            source,
            source_sha256 = Sha256File(source),
            output,
            output_sha256 = Sha256File(output),
            scale,
            scaled_tracks = result.ScaledTracks,
            identity_tracks = result.IdentityTracks,
            launchpoint_tracks = result.LaunchpointTracks,
            launchpoint_extra = launchpointExtra,
            verified = true,
        };
        File.WriteAllText(output + ".scale.json", JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        Console.WriteLine(JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
        return 0;
    }
}
