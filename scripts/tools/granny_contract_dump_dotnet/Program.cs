using System.Runtime.InteropServices;
using System.Text.Json;

internal static class Program
{
    private const string GrannyDll = "granny2.dll";

    [StructLayout(LayoutKind.Sequential)]
    private struct Variant
    {
        public IntPtr Type;
        public IntPtr Object;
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
    private struct ArtToolInfo
    {
        public IntPtr FromArtToolName;
        public int ArtToolMajorRevision;
        public int ArtToolMinorRevision;
        public int ArtToolPointerSize;
        public float UnitsPerMeter;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 3)] public float[] Origin;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 3)] public float[] RightVector;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 3)] public float[] UpVector;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 3)] public float[] BackVector;
        public Variant ExtendedData;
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
    private struct Mesh
    {
        public IntPtr Name;
        public IntPtr PrimaryVertexData;
        public int MorphTargetCount;
        public IntPtr MorphTargets;
        public IntPtr PrimaryTopology;
        public int MaterialBindingCount;
        public IntPtr MaterialBindings;
        public int BoneBindingCount;
        public IntPtr BoneBindings;
        public Variant ExtendedData;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct BoneBinding
    {
        public IntPtr BoneName;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 3)] public float[] OBBMin;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 3)] public float[] OBBMax;
        public int TriangleCount;
        public IntPtr TriangleIndices;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct FileInfo
    {
        public IntPtr ArtToolInfo;
        public IntPtr ExporterInfo;
        public IntPtr FromFileName;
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
    private static extern void GrannyFreeFile(IntPtr file);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern int GrannyGetMeshBindingBoneCount(IntPtr meshBinding);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyNewMeshBinding(IntPtr mesh, IntPtr fromSkeleton, IntPtr toSkeleton);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyFreeMeshBinding(IntPtr meshBinding);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyGetMeshBindingFromBoneIndices(IntPtr meshBinding);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyGetMeshBindingToBoneIndices(IntPtr meshBinding);

    private static IntPtr PtrAt(IntPtr array, int index) => Marshal.ReadIntPtr(array, index * IntPtr.Size);
    private static string Str(IntPtr value) => value == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(value) ?? "";
    private static float[] Round(float[] values) => values.Select(value => MathF.Round(value, 6)).ToArray();

    private static string[] SkeletonBoneNames(IntPtr skeletonAddress)
    {
        if (skeletonAddress == IntPtr.Zero) return [];
        var skeleton = Marshal.PtrToStructure<Skeleton>(skeletonAddress);
        int stride = Marshal.SizeOf<Bone>();
        var names = new string[skeleton.BoneCount];
        for (int index = 0; index < skeleton.BoneCount; index++)
        {
            var bone = Marshal.PtrToStructure<Bone>(IntPtr.Add(skeleton.Bones, index * stride));
            names[index] = Str(bone.Name);
        }
        return names;
    }

    private static string[] MeshBoneNames(Mesh mesh)
    {
        int stride = Marshal.SizeOf<BoneBinding>();
        var names = new string[mesh.BoneBindingCount];
        for (int index = 0; index < mesh.BoneBindingCount; index++)
        {
            var binding = Marshal.PtrToStructure<BoneBinding>(IntPtr.Add(mesh.BoneBindings, index * stride));
            names[index] = Str(binding.BoneName);
        }
        return names;
    }

    private static object[] MeshBoneBindingDetails(Mesh mesh)
    {
        int stride = Marshal.SizeOf<BoneBinding>();
        var details = new object[mesh.BoneBindingCount];
        for (int index = 0; index < mesh.BoneBindingCount; index++)
        {
            var binding = Marshal.PtrToStructure<BoneBinding>(
                IntPtr.Add(mesh.BoneBindings, index * stride)
            );
            details[index] = new
            {
                index,
                name = Str(binding.BoneName),
                obb_min = Round(binding.OBBMin),
                obb_max = Round(binding.OBBMax),
                triangle_count = binding.TriangleCount
            };
        }
        return details;
    }

    private static object ReadTransform(Transform transform) => new
    {
        flags = transform.Flags,
        position = Round(transform.Position),
        orientation_xyzw = Round(transform.Orientation),
        scale_shear_3x3 = Round(transform.ScaleShear)
    };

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
        if (args.Length != 1)
        {
            Console.Error.WriteLine("Usage: granny_contract_dump_dotnet input.gr2");
            return 1;
        }

        string source = Path.GetFullPath(args[0]);
        IntPtr file = GrannyReadEntireFile(source);
        if (file == IntPtr.Zero)
        {
            Console.Error.WriteLine("GrannyReadEntireFile failed.");
            return 3;
        }

        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            object? artTool = null;
            if (info.ArtToolInfo != IntPtr.Zero)
            {
                var value = Marshal.PtrToStructure<ArtToolInfo>(info.ArtToolInfo);
                artTool = new
                {
                    name = Str(value.FromArtToolName),
                    major = value.ArtToolMajorRevision,
                    minor = value.ArtToolMinorRevision,
                    pointer_size = value.ArtToolPointerSize,
                    units_per_meter = value.UnitsPerMeter,
                    origin = Round(value.Origin),
                    right = Round(value.RightVector),
                    up = Round(value.UpVector),
                    back = Round(value.BackVector)
                };
            }

            var skeletonPointers = new HashSet<IntPtr>();
            for (int index = 0; index < info.SkeletonCount; index++)
                skeletonPointers.Add(PtrAt(info.Skeletons, index));

            var models = new List<object>();
            for (int modelIndex = 0; modelIndex < info.ModelCount; modelIndex++)
            {
                IntPtr modelAddress = PtrAt(info.Models, modelIndex);
                string modelName = Str(Marshal.ReadIntPtr(modelAddress, 0));
                int skeletonOffset = FindPointerOffset(modelAddress, skeletonPointers, 128);
                if (skeletonOffset < 0)
                    throw new InvalidDataException($"Cannot locate model skeleton pointer: {modelName}");
                int transformOffset = skeletonOffset + IntPtr.Size;
                var initialPlacement = Marshal.PtrToStructure<Transform>(IntPtr.Add(modelAddress, transformOffset));
                IntPtr skeletonAddress = Marshal.ReadIntPtr(modelAddress, skeletonOffset);
                int meshBindingCountOffset = transformOffset + Marshal.SizeOf<Transform>();
                int meshBindingCount = Marshal.ReadInt32(modelAddress, meshBindingCountOffset);
                IntPtr meshBindingsAddress = Marshal.ReadIntPtr(modelAddress, meshBindingCountOffset + 4);
                if (meshBindingCount < 0 || meshBindingCount > info.MeshCount)
                    throw new InvalidDataException($"Invalid mesh binding count {meshBindingCount}: {modelName}");
                string[] skeletonNames = SkeletonBoneNames(skeletonAddress);
                var meshBindings = new List<object>();
                for (int bindingIndex = 0; bindingIndex < meshBindingCount; bindingIndex++)
                {
                    IntPtr bindingAddress = IntPtr.Add(meshBindingsAddress, bindingIndex * IntPtr.Size);
                    IntPtr meshAddress = Marshal.ReadIntPtr(bindingAddress);
                    var mesh = Marshal.PtrToStructure<Mesh>(meshAddress);
                    string[] meshNames = MeshBoneNames(mesh);
                    object[] meshBindingDetails = MeshBoneBindingDetails(mesh);
                    var mappings = new List<object>();
                    IntPtr runtimeBinding = GrannyNewMeshBinding(meshAddress, skeletonAddress, skeletonAddress);
                    if (runtimeBinding == IntPtr.Zero)
                        throw new InvalidDataException($"GrannyNewMeshBinding failed: {Str(mesh.Name)}");
                    int count;
                    try
                    {
                        count = GrannyGetMeshBindingBoneCount(runtimeBinding);
                        IntPtr fromAddress = GrannyGetMeshBindingFromBoneIndices(runtimeBinding);
                        IntPtr toAddress = GrannyGetMeshBindingToBoneIndices(runtimeBinding);
                        for (int index = 0; index < count; index++)
                        {
                            int fromIndex = Marshal.ReadInt32(fromAddress, index * 4);
                            int toIndex = Marshal.ReadInt32(toAddress, index * 4);
                            mappings.Add(new
                            {
                                from_index = fromIndex,
                                from_name = fromIndex >= 0 && fromIndex < skeletonNames.Length ? skeletonNames[fromIndex] : null,
                                to_index = toIndex,
                                to_name = toIndex >= 0 && toIndex < skeletonNames.Length ? skeletonNames[toIndex] : null
                            });
                        }
                    }
                    finally { GrannyFreeMeshBinding(runtimeBinding); }
                    meshBindings.Add(new
                    {
                        index = bindingIndex,
                        mesh = Str(mesh.Name),
                        mesh_bone_binding_count = mesh.BoneBindingCount,
                        mesh_bone_names = meshNames,
                        mesh_bone_bindings = meshBindingDetails,
                        mapping_count = count,
                        mappings
                    });
                }
                models.Add(new
                {
                    index = modelIndex,
                    name = modelName,
                    memory_layout = new { transform_offset = transformOffset, skeleton_offset = skeletonOffset },
                    initial_placement = ReadTransform(initialPlacement),
                    skeleton = Str(Marshal.PtrToStructure<Skeleton>(skeletonAddress).Name),
                    skeleton_bones = skeletonNames,
                    mesh_binding_count = meshBindingCount,
                    mesh_bindings = meshBindings
                });
            }

            var report = new
            {
                source,
                pointer_size = IntPtr.Size,
                art_tool = artTool,
                counts = new { models = info.ModelCount, meshes = info.MeshCount, skeletons = info.SkeletonCount },
                models
            };
            Console.WriteLine(JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
            return 0;
        }
        finally
        {
            GrannyFreeFile(file);
        }
    }
}
