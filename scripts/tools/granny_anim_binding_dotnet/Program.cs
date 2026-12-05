// granny_anim_binding_dotnet: local binding validator for AoE3 DE GR2
// animations.  Loads a MODEL file (skeleton) and an ANIMATION file, then
//   mode A (--bind, default): performs a REAL granny-runtime sampled animation
//       binding (GrannyInstantiateModel + GrannyPlayControlledAnimation +
//       GrannySetControlClockOnly + GrannySampleModelAnimations) and reports
//       the bound local/world pose of the requested bones at the requested
//       times.  This is the ground-truth "does the runtime evaluate the
//       track onto this bone" check that does not require launching the game.
//   mode B (--index-bind): simulates an engine that binds transform tracks to
//       bones positionally (track i -> bone i, only valid when
//       track count == bone count) and reports the local transform each
//       watched bone would receive.  Used to test the hypothesis that the
//       AoE3 DE runtime takes an index-based fast path when the counts match.
//   --dump-orders: print skeleton bone order and track order side by side.
//   --check <animation_contract.json>: specialized gate mode - verifies the
//       built-in launchpoint station-position and bone_hole_01 scale schedules.
//
// x86 only (granny2.dll is 32-bit); place the compatible runtime next to the exe or on PATH.

using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.Json.Nodes;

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
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern IntPtr GrannyInstantiateModel(IntPtr model);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyFreeModelInstance(IntPtr modelInstance);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern IntPtr GrannyPlayControlledAnimation(float startTime, IntPtr animation, IntPtr modelInstance);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannySetControlClockOnly(IntPtr control, float newCurrentTime);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannySetModelClock(IntPtr modelInstance, float newCurrentTime);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyFreeControl(IntPtr control);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern IntPtr GrannyNewLocalPose(int boneCount);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyFreeLocalPose(IntPtr localPose);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannySampleModelAnimations(IntPtr modelInstance, int firstBone, int boneCount, IntPtr localPose);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern IntPtr GrannyGetLocalPoseTransform(IntPtr localPose, int boneIndex);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern IntPtr GrannyNewWorldPose(int boneCount);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyFreeWorldPose(IntPtr worldPose);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyBuildWorldPose(IntPtr skeleton, int firstBone, int boneCount, IntPtr localPose, IntPtr offset4x4, IntPtr worldPose);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern IntPtr GrannyGetWorldPose4x4(IntPtr worldPose, int boneIndex);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)] private static extern void GrannyEvaluateCurveAtT(
        int dimension,
        [MarshalAs(UnmanagedType.I1)] bool normalize,
        [MarshalAs(UnmanagedType.I1)] bool backwardsLoop,
        IntPtr curve,
        [MarshalAs(UnmanagedType.I1)] bool forwardsLoop,
        float duration,
        float time,
        [Out] float[] result,
        [In] float[] identityVector);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    [return: MarshalAs(UnmanagedType.I1)] private static extern bool GrannyCurveIsIdentity(IntPtr curve);

    private static readonly float[] PositionIdentity = { 0f, 0f, 0f };
    private static readonly float[] OrientationIdentity = { 0f, 0f, 0f, 1f };
    private static readonly float[] ScaleShearIdentity = { 1f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 1f };

    // Skeleton layout (graft-tool-proven x86): skeleton Name@0 BoneCount@4
    // Bones@8 LODType@12; bone stride 152: Name@0 ParentIndex@4 Transform@8.
    private const int BoneStride = 152;

    private static string S(IntPtr p) => p == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(p) ?? "";
    private static IntPtr P(IntPtr array, int i) => Marshal.ReadIntPtr(array, i * IntPtr.Size);

    private static float[] FloatsAt(IntPtr p, int offset, int count)
    {
        var r = new float[count];
        for (int i = 0; i < count; i++) r[i] = Marshal.ReadInt32(p, offset + i * 4) is int raw ? BitConverter.Int32BitsToSingle(raw) : 0;
        return r;
    }

    // granny_transform: Flags@0, Position@4[3], Orientation@16[4], ScaleShear@32[9].
    private static JsonObject TransformJson(IntPtr transform)
    {
        return new JsonObject
        {
            ["flags"] = Marshal.ReadInt32(transform, 0),
            ["position"] = new JsonArray(FloatsAt(transform, 4, 3).Select(f => JsonValue.Create(f)).ToArray<JsonNode?>()),
            ["orientation_xyzw"] = new JsonArray(FloatsAt(transform, 16, 4).Select(f => JsonValue.Create(f)).ToArray<JsonNode?>()),
            ["scale_shear_diagonal"] = new JsonArray(
                JsonValue.Create(FloatsAt(transform, 32, 9)[0]),
                JsonValue.Create(FloatsAt(transform, 32, 9)[4]),
                JsonValue.Create(FloatsAt(transform, 32, 9)[8])),
        };
    }

    private sealed class Bone
    {
        public int Index;
        public string Name = "";
        public int Parent;
        public float[] RestPosition = new float[3];
        public float[] RestOrientation = new float[4];
    }
    private sealed class TrackInfo { public int Index; public string Name = ""; public IntPtr Address; }

    private static int Main(string[] args)
    {
        if (IntPtr.Size != 4) { Console.Error.WriteLine("run as x86; granny2.dll is 32-bit"); return 2; }
        var positional = new List<string>();
        var times = new List<float>();
        var boneNames = new List<string>();
        bool indexBind = false, binarySearchBind = false, dumpOrders = false, restCheck = false, aliasBind = false;
        string? jsonPath = null, checkPath = null;
        for (int i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--times": times.AddRange(args[++i].Split(',').Select(float.Parse)); break;
                case "--bones": boneNames.AddRange(args[++i].Split(',')); break;
                case "--index-bind": indexBind = true; break;
                case "--binary-search-bind": binarySearchBind = true; break;
                case "--alias-bind": aliasBind = true; break;
                case "--dump-orders": dumpOrders = true; break;
                case "--rest-check": restCheck = true; break;
                case "--json": jsonPath = args[++i]; break;
                case "--check": checkPath = args[++i]; break;
                default: positional.Add(args[i]); break;
            }
        }
        if (positional.Count != 2)
        {
            Console.Error.WriteLine("usage: model.gr2 anim.gr2 [--times t,...] [--bones name,...] [--index-bind|--binary-search-bind|--alias-bind] [--dump-orders] [--rest-check] [--check animation_contract.json] [--json out.json]");
            return 2;
        }
        if (times.Count == 0) times.AddRange(new[] { 1.55015f, 2.01019f });
        if (boneNames.Count == 0) boneNames.AddRange(new[] { "bone_launchpoint", "bone_hole_01" });
        if (checkPath != null)
        {
            // Guarantee the gate's required sample times are present.
            for (int k = 0; k < 16; k++) times.Add(CheckStationTime(k));
            times.AddRange(new[] { 1.4f, 2.0f, 3.5f, 3.9f, 4.2f, 4.4f, 4.5f });
            times = times.Distinct().ToList();
        }

        string modelPath = Path.GetFullPath(positional[0]);
        string animPath = Path.GetFullPath(positional[1]);

        IntPtr modelFile = GrannyReadEntireFile(modelPath);
        if (modelFile == IntPtr.Zero) { Console.Error.WriteLine("model read failed"); return 1; }
        IntPtr animFile = GrannyReadEntireFile(animPath);
        if (animFile == IntPtr.Zero) { Console.Error.WriteLine("anim read failed"); return 1; }

        var report = new JsonObject
        {
            ["model"] = modelPath,
            ["anim"] = animPath,
            ["mode"] = indexBind ? "index-bind simulation"
                : binarySearchBind ? "binary-search-bind simulation (engine sorted-lookup hypothesis)"
                : "granny runtime binding",
        };
        int exitCode = 0;
        try
        {
            var modelInfo = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(modelFile));
            var animInfo = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(animFile));
            if (modelInfo.ModelCount < 1 || modelInfo.SkeletonCount < 1)
                throw new InvalidDataException("model file has no model/skeleton");
            if (animInfo.AnimationCount < 1)
                throw new InvalidDataException("anim file has no animation");

            IntPtr model = P(modelInfo.Models, 0);
            IntPtr skeleton = Marshal.ReadIntPtr(model, IntPtr.Size); // granny_model.Skeleton @4
            string skeletonName = S(Marshal.ReadIntPtr(skeleton, 0));
            int boneCount = Marshal.ReadInt32(skeleton, 4);
            IntPtr bonesPtr = Marshal.ReadIntPtr(skeleton, 8);
            if (boneCount < 1 || boneCount > 10000) throw new InvalidDataException($"implausible bone count {boneCount}");
            var bones = new List<Bone>();
            for (int i = 0; i < boneCount; i++)
            {
                IntPtr b = IntPtr.Add(bonesPtr, i * BoneStride);
                // bone: Name@0 ParentIndex@4 LocalTransform@8 (granny_transform:
                // Flags@8, Position@12[3], Orientation@24[4]).
                bones.Add(new Bone
                {
                    Index = i,
                    Name = S(Marshal.ReadIntPtr(b, 0)),
                    Parent = Marshal.ReadInt32(b, 4),
                    RestPosition = FloatsAt(b, 12, 3),
                    RestOrientation = FloatsAt(b, 24, 4),
                });
            }
            report["skeleton"] = new JsonObject
            {
                ["name"] = skeletonName,
                ["bone_count"] = boneCount,
                ["bones"] = new JsonArray(bones.Select(b => (JsonNode?)new JsonObject
                { ["index"] = b.Index, ["name"] = b.Name, ["parent"] = b.Parent }).ToArray()),
            };

            var animation = Marshal.PtrToStructure<Animation>(P(animInfo.Animations, 0));
            IntPtr group = P(animation.TrackGroups, 0);
            string groupName = S(Marshal.ReadIntPtr(group, 0));
            int trackCount = Marshal.ReadInt32(group, 12);
            IntPtr tracksPtr = Marshal.ReadIntPtr(group, 16);
            int stride = Marshal.SizeOf<TransformTrack>();
            var tracks = new List<TrackInfo>();
            for (int i = 0; i < trackCount; i++)
            {
                IntPtr tp = IntPtr.Add(tracksPtr, i * stride);
                tracks.Add(new TrackInfo { Index = i, Name = S(Marshal.PtrToStructure<TransformTrack>(tp).Name), Address = tp });
            }
            report["track_group"] = new JsonObject
            {
                ["name"] = groupName,
                ["transform_track_count"] = trackCount,
                ["duration"] = animation.Duration,
                ["tracks"] = new JsonArray(tracks.Select(t => (JsonNode?)new JsonObject
                { ["index"] = t.Index, ["name"] = t.Name }).ToArray()),
            };
            bool countMatch = trackCount == boneCount;
            report["track_count_equals_bone_count"] = countMatch;
            bool ordinalSorted = true;
            string? firstInversion = null;
            for (int i = 1; i < trackCount; i++)
            {
                if (string.CompareOrdinal(tracks[i].Name, tracks[i - 1].Name) < 0)
                {
                    ordinalSorted = false;
                    firstInversion = $"track[{i - 1}] '{tracks[i - 1].Name}' > track[{i}] '{tracks[i].Name}'";
                    break;
                }
            }
            report["tracks_ordinal_sorted"] = ordinalSorted;
            if (firstInversion != null) report["first_sort_inversion"] = firstInversion;

            if (dumpOrders)
            {
                Console.WriteLine($"skeleton '{skeletonName}' bones={boneCount}  track group '{groupName}' tracks={trackCount}  count_match={countMatch}");
                for (int i = 0; i < Math.Max(boneCount, trackCount); i++)
                {
                    string b = i < boneCount ? $"{i,3} {bones[i].Name}" : "    -";
                    string t = i < trackCount ? $"{i,3} {tracks[i].Name}" : "    -";
                    Console.WriteLine($"bone {b}   | track {t}");
                }
            }

            var watched = new List<(Bone bone, TrackInfo? nameMatched)>();
            foreach (string name in boneNames)
            {
                var bone = bones.FirstOrDefault(b => string.Equals(b.Name, name, StringComparison.OrdinalIgnoreCase));
                if (bone == null) throw new InvalidDataException($"bone '{name}' not in skeleton");
                var track = tracks.FirstOrDefault(t => Canonical(t.Name) == Canonical(bone.Name));
                watched.Add((bone, track));
            }

            if (indexBind)
            {
                var result = new JsonObject
                {
                    ["valid"] = countMatch,
                    ["note"] = countMatch
                        ? "positional binding track i -> bone i (engine fast-path hypothesis)"
                        : $"INVALID: track count {trackCount} != bone count {boneCount}; an index-binding engine cannot take the fast path and must fall back to name binding",
                };
                var perBone = new JsonObject();
                foreach (var (bone, _) in watched)
                {
                    var entry = new JsonObject { ["bone_index"] = bone.Index };
                    if (bone.Index < trackCount)
                    {
                        TrackInfo track = tracks[bone.Index];
                        entry["bound_track_index"] = track.Index;
                        entry["bound_track_name"] = track.Name;
                        var perTime = new JsonObject();
                        foreach (float t in times)
                            perTime[t.ToString("R")] = SampleTrackJson(track, animation.Duration, t);
                        entry["samples"] = perTime;
                    }
                    else entry["bound_track_index"] = null;
                    perBone[bone.Name] = entry;
                }
                result["bones"] = perBone;
                report["index_bind"] = result;
                foreach (var (bone, _) in watched)
                {
                    if (bone.Index < trackCount)
                        Console.WriteLine($"index-bind: bone[{bone.Index}] {bone.Name} <- track[{bone.Index}] {tracks[bone.Index].Name}");
                    else
                        Console.WriteLine($"index-bind: bone[{bone.Index}] {bone.Name} <- (no track)");
                }
            }
            else if (binarySearchBind)
            {
                // Simulates an engine that resolves bone -> track with a binary
                // search over the transform track array using ORDINAL name
                // comparison (valid only when the array is ordinal-sorted, as
                // in every official file).  A miss means the bone keeps its
                // rest pose: the track is never evaluated.
                var result = new JsonObject
                {
                    ["tracks_ordinal_sorted"] = ordinalSorted,
                    ["note"] = ordinalSorted
                        ? "array sorted; binary search valid"
                        : $"ARRAY NOT ORDINAL-SORTED ({firstInversion}); binary search lookups may miss existing tracks",
                };
                var perBone = new JsonObject();
                foreach (var (bone, _) in watched)
                {
                    int found = BinarySearchTrack(tracks, bone.Name);
                    var entry = new JsonObject { ["bone_index"] = bone.Index };
                    if (found >= 0)
                    {
                        entry["bound_track_index"] = found;
                        entry["bound_track_name"] = tracks[found].Name;
                        var perTime = new JsonObject();
                        foreach (float t in times)
                            perTime[t.ToString("R")] = SampleTrackJson(tracks[found], animation.Duration, t);
                        entry["samples"] = perTime;
                    }
                    else
                    {
                        entry["bound_track_index"] = null;
                        entry["bound_track_name"] = null;
                        entry["effect"] = "NOT FOUND by binary search -> bone keeps rest pose (track never evaluated)";
                    }
                    perBone[bone.Name] = entry;
                    Console.WriteLine(found >= 0
                        ? $"binsearch-bind: bone[{bone.Index}] {bone.Name} <- track[{found}] {tracks[found].Name}"
                        : $"binsearch-bind: bone[{bone.Index}] {bone.Name} <- NOT FOUND (frozen at rest pose)");
                }
                result["bones"] = perBone;
                report["binary_search_bind"] = result;
            }
            else
            {
                // Canonical name matching above is descriptive only. The SDK
                // default binding does NOT inherit AoE3's name aliases. A
                // same-name-after-normalization track can otherwise appear
                // falsely motionless because the SDK leaves the bone at rest.
                foreach (var (bone, matched) in watched)
                    if (!aliasBind && matched != null && matched.Name != bone.Name)
                        throw new InvalidDataException($"Cannot validate '{bone.Name}' with default SDK binding: " +
                            $"matching track is named '{matched.Name}'. Canonical-name similarity is not a binding. " +
                            "Sample the exact track directly or use an explicitly verified alias-binding adapter.");
                var boundSamples = RunGrannyBinding(model, skeleton, skeletonName, group, boneCount, P(animInfo.Animations, 0), watched.Select(w => w.bone).ToList(), times, aliasBind);
                report["granny_binding"] = boundSamples;
                foreach (var (bone, nameMatched) in watched)
                {
                    var samples = (JsonObject)boundSamples[bone.Name]!;
                    Console.WriteLine($"granny-bind: bone[{bone.Index}] {bone.Name} (canonical track match: {(nameMatched == null ? "NONE" : $"track[{nameMatched.Index}] {nameMatched.Name}")})");
                    foreach (float t in times)
                    {
                        var s = (JsonObject)((JsonObject)samples["samples"]!)[t.ToString("R")]!;
                        Console.WriteLine($"  t={t,8:F5}  local pos {s["position"]}  scale diag {s["scale_shear_diagonal"]}  world {s["world_translation_row3"]}");
                    }
                }
            }

            if (checkPath != null)
            {
                var source = indexBind ? (JsonObject?)report["index_bind"]
                    : binarySearchBind ? (JsonObject?)report["binary_search_bind"]
                    : (JsonObject?)report["granny_binding"];
                bool expectHoles = tracks.Any(t => t.Name == "bone_hole_01");
                var check = RunCheck(checkPath, source, expectHoles);
                report["check"] = check;
                exitCode = (bool)check["passed"]! ? 0 : 3;
                Console.WriteLine($"check: {(exitCode == 0 ? "PASS" : "FAIL")}");
                foreach (var f in (JsonArray)check["failures"]!) Console.WriteLine($"  FAIL: {f}");
            }

            if (restCheck)
            {
                // Assert every watched bone's SAMPLED local position/orientation
                // equals the skeleton rest pose at all sampled times (scale is
                // exempt: hole tracks animate it by design).
                var grannySamples = (JsonObject?)report["granny_binding"];
                var failures = new JsonArray();
                var detail = new JsonObject();
                if (grannySamples == null) failures.Add("rest-check requires granny-bind mode");
                else
                {
                    foreach (var (bone, _) in watched)
                    {
                        float maxPos = 0f, maxAng = 0f;
                        var samples = (JsonObject?)grannySamples[bone.Name]?["samples"];
                        if (samples == null) { failures.Add($"{bone.Name}: no samples"); continue; }
                        foreach (var (key, node) in samples)
                        {
                            var s = (JsonObject)node!;
                            var pos = s["position"]!.AsArray().Select(v => v!.GetValue<float>()).ToArray();
                            var ori = s["orientation_xyzw"]!.AsArray().Select(v => v!.GetValue<float>()).ToArray();
                            float posErr = MathF.Sqrt(pos.Zip(bone.RestPosition, (a, b) => (a - b) * (a - b)).Sum());
                            float dot = Math.Abs(ori.Zip(bone.RestOrientation, (a, b) => a * b).Sum());
                            float ang = 2f * MathF.Acos(Math.Min(1f, dot)) * 180f / MathF.PI;
                            maxPos = Math.Max(maxPos, posErr);
                            maxAng = Math.Max(maxAng, ang);
                            if (posErr > 1e-4f) failures.Add($"{bone.Name} t={key}: position error {posErr:E3} vs rest");
                            if (ang > 0.01f) failures.Add($"{bone.Name} t={key}: orientation {ang:F3} deg off rest");
                        }
                        detail[bone.Name] = new JsonObject
                        {
                            ["rest_position"] = new JsonArray(bone.RestPosition.Select(f => (JsonNode?)JsonValue.Create(f)).ToArray()),
                            ["rest_orientation_xyzw"] = new JsonArray(bone.RestOrientation.Select(f => (JsonNode?)JsonValue.Create(f)).ToArray()),
                            ["max_position_error"] = maxPos,
                            ["max_orientation_error_deg"] = maxAng,
                        };
                    }
                }
                report["rest_check"] = new JsonObject { ["passed"] = failures.Count == 0, ["failures"] = failures, ["bones"] = detail };
                if (failures.Count > 0) exitCode = 3;
                Console.WriteLine($"rest-check: {(failures.Count == 0 ? "PASS" : "FAIL")}");
                foreach (var f in failures) Console.WriteLine($"  FAIL: {f}");
            }

            if (jsonPath != null)
                File.WriteAllText(Path.GetFullPath(jsonPath), report.ToJsonString(new JsonSerializerOptions
                {
                    WriteIndented = true,
                    TypeInfoResolver = new System.Text.Json.Serialization.Metadata.DefaultJsonTypeInfoResolver(),
                }));
        }
        finally
        {
            GrannyFreeFile(animFile);
            GrannyFreeFile(modelFile);
        }
        return exitCode;
    }

    private static string Canonical(string name) => name.Replace(' ', '_').ToLowerInvariant();

    // Ordinal binary search for an exact track-name match; -1 when not found.
    private static int BinarySearchTrack(List<TrackInfo> tracks, string name)
    {
        int lo = 0, hi = tracks.Count - 1;
        while (lo <= hi)
        {
            int mid = (lo + hi) / 2;
            int cmp = string.CompareOrdinal(tracks[mid].Name, name);
            if (cmp == 0) return mid;
            if (cmp < 0) lo = mid + 1; else hi = mid - 1;
        }
        return -1;
    }

    private static JsonObject RunGrannyBinding(
        IntPtr model, IntPtr skeleton, string skeletonName, IntPtr group, int boneCount, IntPtr animation,
        List<Bone> watched, List<float> times, bool aliasBind)
    {
        IntPtr mi = GrannyInstantiateModel(model);
        if (mi == IntPtr.Zero) throw new InvalidOperationException("GrannyInstantiateModel failed");
        IntPtr localPose = GrannyNewLocalPose(boneCount);
        IntPtr worldPose = GrannyNewWorldPose(boneCount);
        var aliasPatches = new List<(IntPtr address, IntPtr original, IntPtr replacement)>();
        if (aliasBind)
        {
            int trackCount = Marshal.ReadInt32(group, 12);
            IntPtr tracksPtr = Marshal.ReadIntPtr(group, 16);
            int stride = Marshal.SizeOf<TransformTrack>();
            for (int i = 0; i < trackCount; i++)
            {
                IntPtr trackAddress = IntPtr.Add(tracksPtr, i * stride);
                var track = Marshal.PtrToStructure<TransformTrack>(trackAddress);
                string trackName = S(track.Name);
                var bone = watched.FirstOrDefault(b => Canonical(b.Name) == Canonical(trackName));
                if (bone == null || bone.Name == trackName) continue;
                IntPtr replacement = Marshal.StringToHGlobalAnsi(bone.Name);
                aliasPatches.Add((trackAddress, track.Name, replacement));
                Marshal.WriteIntPtr(trackAddress, 0, replacement);
            }
        }
        // Granny binds a track group to the model instance by matching the
        // group name against the skeleton name; AoE3 files use ' ' in group
        // names vs '_' in skeleton names, so patch the (in-memory) group name
        // for the duration of the bind.
        IntPtr patchedName = Marshal.StringToHGlobalAnsi(skeletonName);
        IntPtr originalName = Marshal.ReadIntPtr(group, 0);
        Marshal.WriteIntPtr(group, 0, patchedName);
        IntPtr control;
        try
        {
            control = GrannyPlayControlledAnimation(0f, animation, mi);
        }
        finally
        {
            Marshal.WriteIntPtr(group, 0, originalName);
            Marshal.FreeHGlobal(patchedName);
            foreach (var patch in aliasPatches)
            {
                Marshal.WriteIntPtr(patch.address, 0, patch.original);
                Marshal.FreeHGlobal(patch.replacement);
            }
        }
        if (control == IntPtr.Zero) throw new InvalidOperationException("GrannyPlayControlledAnimation failed (no binding)");
        try
        {
            var result = new JsonObject();
            foreach (var bone in watched)
                result[bone.Name] = new JsonObject { ["bone_index"] = bone.Index, ["samples"] = new JsonObject() };
            foreach (float t in times.OrderBy(x => x))
            {
                GrannySetModelClock(mi, t);
                GrannySampleModelAnimations(mi, 0, boneCount, localPose);
                GrannyBuildWorldPose(skeleton, 0, boneCount, localPose, IntPtr.Zero, worldPose);
                foreach (var bone in watched)
                {
                    var entry = TransformJson(GrannyGetLocalPoseTransform(localPose, bone.Index));
                    IntPtr m = GrannyGetWorldPose4x4(worldPose, bone.Index);
                    float[] row3 = FloatsAt(m, 48, 3); // row-vector convention: translation in row 3
                    float[] col3 = { FloatsAt(m, 0, 16)[3], FloatsAt(m, 0, 16)[7], FloatsAt(m, 0, 16)[11] };
                    entry["world_translation_row3"] = new JsonArray(row3.Select(f => (JsonNode?)JsonValue.Create(f)).ToArray());
                    entry["world_translation_col3"] = new JsonArray(col3.Select(f => (JsonNode?)JsonValue.Create(f)).ToArray());
                    // Full 4x4 so callers can compose bone-relative rigid transforms (rotation included).
                    entry["world_4x4_row3_translation"] = new JsonArray(FloatsAt(m, 0, 16).Select(f => (JsonNode?)JsonValue.Create(f)).ToArray());
                    ((JsonObject)result[bone.Name]!["samples"]!)[t.ToString("R")] = entry;
                }
            }
            return result;
        }
        finally
        {
            GrannyFreeControl(control);
            GrannyFreeWorldPose(worldPose);
            GrannyFreeLocalPose(localPose);
            GrannyFreeModelInstance(mi);
        }
    }

    private static JsonObject SampleTrackJson(TrackInfo track, float duration, float t)
    {
        int posOff = Marshal.OffsetOf<TransformTrack>(nameof(TransformTrack.PositionCurve)).ToInt32();
        int oriOff = Marshal.OffsetOf<TransformTrack>(nameof(TransformTrack.OrientationCurve)).ToInt32();
        int scaleOff = Marshal.OffsetOf<TransformTrack>(nameof(TransformTrack.ScaleShearCurve)).ToInt32();
        var pos = new float[3]; var ori = new float[4]; var ss = new float[9];
        IntPtr posCurve = IntPtr.Add(track.Address, posOff);
        IntPtr oriCurve = IntPtr.Add(track.Address, oriOff);
        IntPtr scaleCurve = IntPtr.Add(track.Address, scaleOff);
        if (!GrannyCurveIsIdentity(posCurve))
            GrannyEvaluateCurveAtT(3, false, false, posCurve, false, duration, t, pos, PositionIdentity);
        if (!GrannyCurveIsIdentity(oriCurve))
            GrannyEvaluateCurveAtT(4, true, false, oriCurve, false, duration, t, ori, OrientationIdentity);
        else ori = (float[])OrientationIdentity.Clone();
        if (!GrannyCurveIsIdentity(scaleCurve))
            GrannyEvaluateCurveAtT(9, false, false, scaleCurve, false, duration, t, ss, ScaleShearIdentity);
        else ss = (float[])ScaleShearIdentity.Clone();
        return new JsonObject
        {
            ["position"] = new JsonArray(pos.Select(f => (JsonNode?)JsonValue.Create(f)).ToArray()),
            ["orientation_xyzw"] = new JsonArray(ori.Select(f => (JsonNode?)JsonValue.Create(f)).ToArray()),
            ["scale_shear_diagonal"] = new JsonArray(JsonValue.Create(ss[0]), JsonValue.Create(ss[4]), JsonValue.Create(ss[8])),
        };
    }

    // Specialized gate mode: verifies the built-in station contract using the
    // samples already in the report (mode A: granny_binding samples at the
    // 16 station times must be requested via --times; hole schedule via the
    // bone_hole_01 samples). It re-checks sampled times plus hard requirements.
    private static float CheckStationTime(int k) => 3.5f * (0.4429f + k * 0.03286f);

    private static JsonObject RunCheck(string tablesPath, JsonObject? source, bool expectHoles)
    {
        using var doc = JsonDocument.Parse(File.ReadAllText(Path.GetFullPath(tablesPath)));
        var root = doc.RootElement;
        var stations = root.GetProperty("stations_local_serpentine").EnumerateArray()
            .Select(e => e.EnumerateArray().Select(x => x.GetSingle()).ToArray()).ToArray();
        float StationTime(int k) => CheckStationTime(k);

        var failures = new JsonArray();
        if (source == null) { failures.Add("no binding samples in report"); }
        else
        {
            var byBone = (JsonObject?)source["bones"] ?? source;
            var lpSamples = byBone["bone_launchpoint"]?["samples"] as JsonObject;
            if (lpSamples == null) failures.Add("bone_launchpoint: NOT BOUND (no samples; bone frozen at rest pose)");
            for (int k = 0; k < 16 && lpSamples != null; k++)
            {
                string key = StationTime(k).ToString("R");
                if (lpSamples[key] is not JsonObject s) { failures.Add($"station {k}: t={key} not sampled"); continue; }
                var pos = s["position"]!.AsArray().Select(v => v!.GetValue<float>()).ToArray();
                float err = MathF.Sqrt(pos.Zip(stations[k], (a, b) => (a - b) * (a - b)).Sum());
                if (err > 0.002f) failures.Add($"station {k}: t={key} error {err:F6} (got [{pos[0]:F6},{pos[1]:F6},{pos[2]:F6}] want [{stations[k][0]:F6},{stations[k][1]:F6},{stations[k][2]:F6}])");
            }
            var holeSamples = expectHoles ? byBone["bone_hole_01"]?["samples"] as JsonObject : null;
            if (holeSamples == null && expectHoles) failures.Add("bone_hole_01: NOT BOUND (no samples)");
            if (holeSamples != null)
            {
                // New (4.5s) schedule: hidden through the 3.9s refill start,
                // convex ramp (3.9, 4.4), fully refilled from 4.4.
                foreach (var (t, lo, hi) in new[]
                {
                    (1.4f, 0.99f, 1.01f),   // loaded before fire
                    (2.0f, 0.005f, 0.02f),  // hidden after fire
                    (3.5f, 0.005f, 0.02f),  // still hidden (buffer after last shot)
                    (3.9f, 0.005f, 0.02f),  // refill just starting
                    (4.2f, 0.30f, 1.01f),   // mid-ramp
                    (4.4f, 0.99f, 1.01f),   // refill complete
                    (4.5f, 0.99f, 1.01f),   // end
                })
                {
                    string key = t.ToString("R");
                    if (holeSamples[key] is not JsonObject s) { failures.Add($"hole_01: t={key} not sampled"); continue; }
                    float scale = s["scale_shear_diagonal"]![0]!.GetValue<float>();
                    if (scale < lo || scale > hi) failures.Add($"hole_01: t={t} scale {scale:F5} outside [{lo},{hi}]");
                }
            }
        }
        return new JsonObject { ["passed"] = failures.Count == 0, ["failures"] = failures };
    }
}
