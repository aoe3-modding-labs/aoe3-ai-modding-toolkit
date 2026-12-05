using System.Runtime.InteropServices;

internal static class Program
{
    private const string GrannyDll = "granny2.dll";

    [StructLayout(LayoutKind.Sequential)] private struct Variant { public IntPtr Type, Object; }
    [StructLayout(LayoutKind.Sequential)] private struct Curve2 { public Variant CurveData; }
    [StructLayout(LayoutKind.Sequential)] private struct TransformTrack
    {
        public IntPtr Name;
        public int Flags;
        public Curve2 OrientationCurve, PositionCurve, ScaleShearCurve;
    }
    [StructLayout(LayoutKind.Sequential)] private struct Animation
    {
        public IntPtr Name;
        public float Duration, TimeStep, Oversampling;
        public int TrackGroupCount;
        public IntPtr TrackGroups;
        public int DefaultLoopCount, Flags;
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
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyFreeFile(IntPtr file);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern int GrannyCurveGetKnotCount(IntPtr curve);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern int GrannyCurveGetDimension(IntPtr curve);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyEvaluateCurveAtT(int dimension, bool normalize, bool backwardsLoop, IntPtr curve, bool forwardsLoop, float duration, float t, [Out] float[] result, bool identity);
    private static float currentDuration = 1.333333f;
    private static bool dumpValues = false;
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern int GrannyCurveGetDegree(IntPtr curve);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] [return: MarshalAs(UnmanagedType.I1)] private static extern bool GrannyCurveIsIdentity(IntPtr curve);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] [return: MarshalAs(UnmanagedType.I1)] private static extern bool GrannyCurveIsKeyframed(IntPtr curve);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] [return: MarshalAs(UnmanagedType.I1)] private static extern bool GrannyCurveIsConstantOrIdentity(IntPtr curve);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] [return: MarshalAs(UnmanagedType.I1)] private static extern bool GrannyTransformTrackIsAnimated(IntPtr track);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] [return: MarshalAs(UnmanagedType.I1)] private static extern bool GrannyTransformTrackIsIdentity(IntPtr track);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] [return: MarshalAs(UnmanagedType.I1)] private static extern bool GrannyTransformTrackHasKeyframedCurves(IntPtr track);

    private static string S(IntPtr p) => p == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(p) ?? "";
    private static IntPtr P(IntPtr array, int i) => Marshal.ReadIntPtr(array, i * IntPtr.Size);

    private static void DumpCurve(string label, IntPtr curve)
    {
        var c = Marshal.PtrToStructure<Curve2>(curve);
        int format = c.CurveData.Object == IntPtr.Zero ? -1 : Marshal.ReadByte(c.CurveData.Object, 0);
        Console.WriteLine($"      {label}: format={format} degree={GrannyCurveGetDegree(curve)} knots={GrannyCurveGetKnotCount(curve)} dimension={GrannyCurveGetDimension(curve)} identity={(GrannyCurveIsIdentity(curve)?1:0)} keyframed={(GrannyCurveIsKeyframed(curve)?1:0)} constant_or_identity={(GrannyCurveIsConstantOrIdentity(curve)?1:0)}");
        if (dumpValues && label == "position")
        {
            int dimension = GrannyCurveGetDimension(curve);
            foreach (float t in new[] { 0f, currentDuration * 0.5f, currentDuration })
            {
                var values = new float[dimension];
                GrannyEvaluateCurveAtT(dimension, false, false, curve, false, currentDuration, t, values, false);
                Console.WriteLine($"        t={t}: {string.Join(",", values)}");
            }
        }
    }

    private static void Dump(string path)
    {
        Console.WriteLine($"=== {path} ===");
        IntPtr file = GrannyReadEntireFile(path);
        if (file == IntPtr.Zero) { Console.WriteLine("ERROR: GrannyReadEntireFile failed\n"); return; }
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            Console.WriteLine($"models={info.ModelCount} skeletons={info.SkeletonCount} meshes={info.MeshCount} animations={info.AnimationCount}");
            for (int ai = 0; ai < info.AnimationCount; ai++)
            {
                var anim = Marshal.PtrToStructure<Animation>(P(info.Animations, ai));
                currentDuration = anim.Duration;
                Console.WriteLine($"  animation[{ai}]: name={S(anim.Name)} duration={anim.Duration:F6} timestep={anim.TimeStep:F6} trackgroups={anim.TrackGroupCount}");
                for (int gi = 0; gi < anim.TrackGroupCount; gi++)
                {
                    IntPtr gp = P(anim.TrackGroups, gi);
                    string gname = S(Marshal.ReadIntPtr(gp, 0));
                    int vectorCount = Marshal.ReadInt32(gp, 4);
                    int transformCount = Marshal.ReadInt32(gp, 12);
                    IntPtr tracks = Marshal.ReadIntPtr(gp, 16);
                    int textCount = Marshal.ReadInt32(gp, 28);
                    Console.WriteLine($"    track_group[{gi}]: name={gname} transform_tracks={transformCount} vector_tracks={vectorCount} text_tracks={textCount}");
                    int size = Marshal.SizeOf<TransformTrack>();
                    int orientationOffset = Marshal.OffsetOf<TransformTrack>(nameof(TransformTrack.OrientationCurve)).ToInt32();
                    int positionOffset = Marshal.OffsetOf<TransformTrack>(nameof(TransformTrack.PositionCurve)).ToInt32();
                    int scaleOffset = Marshal.OffsetOf<TransformTrack>(nameof(TransformTrack.ScaleShearCurve)).ToInt32();
                    for (int ti = 0; ti < transformCount; ti++)
                    {
                        IntPtr tp = IntPtr.Add(tracks, ti * size);
                        var track = Marshal.PtrToStructure<TransformTrack>(tp);
                        Console.WriteLine($"    track[{ti:D2}]: name={S(track.Name)} flags={track.Flags} animated={(GrannyTransformTrackIsAnimated(tp)?1:0)} identity={(GrannyTransformTrackIsIdentity(tp)?1:0)} keyframed={(GrannyTransformTrackHasKeyframedCurves(tp)?1:0)}");
                        DumpCurve("orientation", IntPtr.Add(tp, orientationOffset));
                        DumpCurve("position", IntPtr.Add(tp, positionOffset));
                        DumpCurve("scaleshear", IntPtr.Add(tp, scaleOffset));
                    }
                }
            }
            Console.WriteLine();
        }
        finally { GrannyFreeFile(file); }
    }

    private static int Main(string[] args)
    {
        if (IntPtr.Size != 4) { Console.Error.WriteLine("ERROR: run as x86; Granny SDK DLL is 32-bit."); return 2; }
        int firstFile = 0;
        StreamWriter? output = null;
        if (args.Length >= 2 && args[0] == "--output")
        {
            output = new StreamWriter(Path.GetFullPath(args[1]), false, new System.Text.UTF8Encoding(false)) { AutoFlush = true };
            Console.SetOut(output);
            firstFile = 2;
        }
        if (args.Length == firstFile) { Console.Error.WriteLine("Usage: granny_anim_dump_dotnet [--output dump.txt] file1.gr2 [file2.gr2 ...]"); return 1; }
        dumpValues = args.Contains("--values");
        for (int i = firstFile; i < args.Length; i++) if (args[i] != "--values") Dump(Path.GetFullPath(args[i]));
        output?.Dispose();
        return 0;
    }
}
