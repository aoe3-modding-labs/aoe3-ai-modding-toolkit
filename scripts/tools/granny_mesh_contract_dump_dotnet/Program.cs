// granny_mesh_contract_dump: dump the mesh/skeleton/material contract of an
// AoE3 DE GR2 via the official 32-bit granny2.dll — per-mesh name, material
// binding names, bone binding names, group material indices, vertex/triangle
// counts, plus full skeleton bone transforms. Used to replicate official
// container contracts (main / con_stage3 / damaged) when authoring donor
// geometry for granny_mesh_graft_dotnet.
//
// Usage: granny_mesh_contract_dump <input.gr2> <output.json>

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
    private struct MaterialBinding
    {
        public IntPtr Material;
    }

    [StructLayout(LayoutKind.Sequential)]
    // 36 bytes in this granny2.dll x86 (no ExtendedData); stride-probe measured
    // 2026-08-21. The 44-byte form crashed on any mesh with >1 binding.
    private struct BoneBinding
    {
        public IntPtr BoneName;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 3)] public float[] OBBMin;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 3)] public float[] OBBMax;
        public int TriangleCount;
        public IntPtr TriangleIndices;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct VertexData
    {
        public IntPtr VertexType;
        public int VertexCount;
        public IntPtr VertexComponentNames;
        public int VertexComponentNameCount;
        public IntPtr Vertices;
        public Variant ExtendedData;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct TriTopology
    {
        public int GroupCount;
        public IntPtr Groups;
        public int IndexCount;
        public IntPtr Indices;
        public IntPtr MaterialIndices;
        public Variant ExtendedData;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct TriGroup
    {
        public int MaterialIndex;
        public int TriFirst;
        public int TriCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Skeleton
    {
        public IntPtr Name;
        public int BoneCount;
        public IntPtr Bones;
        public int LODType;
        public Variant ExtendedData;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Bone
    {
        public IntPtr Name;
        public int ParentIndex;
        public Transform Transform;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 16)] public float[] InverseWorld4x4;
        public float LODError;
        public Variant ExtendedData;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Transform
    {
        public int Flags;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 3)] public float[] Position;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 4)] public float[] Orientation;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 9)] public float[] ScaleShear;
    }

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern IntPtr GrannyReadEntireFile(string fileName);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyGetFileInfo(IntPtr file);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyFreeFile(IntPtr file);

    private static string Str(IntPtr address) =>
        address == IntPtr.Zero ? "" : (Marshal.PtrToStringAnsi(address) ?? "");

    private static IntPtr PtrAt(IntPtr baseAddress, int index, int stride) =>
        IntPtr.Add(baseAddress, index * stride);

    private static int Main(string[] args)
    {
        if (IntPtr.Size != 4)
        {
            Console.Error.WriteLine("Run as x86; the compatible Granny runtime is 32-bit.");
            return 2;
        }
        if (args.Length < 2 || args.Length > 3)
        {
            Console.Error.WriteLine("Usage: granny_mesh_contract_dump <input.gr2> <output.json> [--skeleton-only]");
            return 1;
        }
        bool skeletonOnly = args.Length == 3 && args[2] == "--skeleton-only";

        string inputPath = Path.GetFullPath(args[0]);
        string outputPath = Path.GetFullPath(args[1]);
        IntPtr file = GrannyReadEntireFile(inputPath);
        if (file == IntPtr.Zero)
        {
            Console.Error.WriteLine($"GrannyReadEntireFile failed: {inputPath}");
            return 1;
        }

        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));

            var materials = new List<string>();
            for (int i = 0; i < info.MaterialCount; i++)
            {
                IntPtr materialAddress = PtrAt(info.Materials, i, IntPtr.Size);
                IntPtr material = Marshal.ReadIntPtr(materialAddress);
                materials.Add(Str(Marshal.ReadIntPtr(material)));
            }

            var skeletons = new List<object>();
            for (int i = 0; i < info.SkeletonCount; i++)
            {
                IntPtr skeletonAddress = PtrAt(info.Skeletons, i, IntPtr.Size);
                var skeleton = Marshal.PtrToStructure<Skeleton>(Marshal.ReadIntPtr(skeletonAddress));
                var bones = new List<object>();
                for (int b = 0; b < skeleton.BoneCount; b++)
                {
                    var bone = Marshal.PtrToStructure<Bone>(PtrAt(skeleton.Bones, b, Marshal.SizeOf<Bone>()));
                    bones.Add(new
                    {
                        index = b,
                        name = Str(bone.Name),
                        parent_index = bone.ParentIndex,
                        local_position = bone.Transform.Position,
                        local_orientation_xyzw = bone.Transform.Orientation,
                        local_scale_shear_3x3 = bone.Transform.ScaleShear,
                        inverse_world_4x4 = bone.InverseWorld4x4,
                        lod_error = bone.LODError,
                    });
                }
                skeletons.Add(new { index = i, name = Str(skeleton.Name), bone_count = skeleton.BoneCount, bones });
            }

            var meshes = new List<object>();
            if (!skeletonOnly)
            {
            Console.Error.WriteLine($"mesh_count={info.MeshCount} material_count={info.MaterialCount} skeleton_count={info.SkeletonCount}");
            for (int i = 0; i < info.SkeletonCount; i++)
            {
                IntPtr skelAddr = Marshal.ReadIntPtr(info.Skeletons, checked(i * IntPtr.Size));
                var sk = Marshal.PtrToStructure<Skeleton>(skelAddr);
                Console.Error.WriteLine($"skeleton[{i}] name={Str(sk.Name)} bone_count={sk.BoneCount}");
                for (int b = 0; b < sk.BoneCount && b < 600; b++)
                {
                    var bone = Marshal.PtrToStructure<Bone>(PtrAt(sk.Bones, b, Marshal.SizeOf<Bone>()));
                    Console.Error.WriteLine($"  bone[{b}] {Str(bone.Name)}");
                }
            }
            for (int i = 0; i < info.MeshCount; i++)
            {
                IntPtr meshAddress = Marshal.ReadIntPtr(info.Meshes, checked(i * IntPtr.Size));
                var mesh = Marshal.PtrToStructure<Mesh>(meshAddress);
                Console.Error.WriteLine($"mesh[{i}] name={Str(mesh.Name)} mat_bindings={mesh.MaterialBindingCount} bone_bindings={mesh.BoneBindingCount} vdata={mesh.PrimaryVertexData} topo={mesh.PrimaryTopology}");

                var materialNames = new List<string>();
                if (mesh.MaterialBindings != IntPtr.Zero && mesh.MaterialBindingCount is >= 0 and <= 64)
                {
                    for (int m = 0; m < mesh.MaterialBindingCount; m++)
                    {
                        var binding = Marshal.PtrToStructure<MaterialBinding>(
                            PtrAt(mesh.MaterialBindings, m, Marshal.SizeOf<MaterialBinding>()));
                        materialNames.Add(binding.Material == IntPtr.Zero ? "" : Str(Marshal.ReadIntPtr(binding.Material)));
                    }
                }

                var boneNames = new List<string>();
                if (mesh.BoneBindings != IntPtr.Zero && mesh.BoneBindingCount is >= 0 and <= 256)
                {
                    for (int b = 0; b < mesh.BoneBindingCount; b++)
                    {
                        var binding = Marshal.PtrToStructure<BoneBinding>(
                            PtrAt(mesh.BoneBindings, b, Marshal.SizeOf<BoneBinding>()));
                        boneNames.Add(Str(binding.BoneName));
                    }
                }

                int vertexCount = 0;
                if (mesh.PrimaryVertexData != IntPtr.Zero)
                {
                    vertexCount = Marshal.PtrToStructure<VertexData>(mesh.PrimaryVertexData).VertexCount;
                }

                int triangleCount = 0;
                var groups = new List<object>();
                if (mesh.PrimaryTopology != IntPtr.Zero)
                {
                    var topology = Marshal.PtrToStructure<TriTopology>(mesh.PrimaryTopology);
                    triangleCount = topology.IndexCount / 3;
                    for (int g = 0; g < topology.GroupCount; g++)
                    {
                        var group = Marshal.PtrToStructure<TriGroup>(
                            PtrAt(topology.Groups, g, Marshal.SizeOf<TriGroup>()));
                        groups.Add(new { material_index = group.MaterialIndex, tri_first = group.TriFirst, tri_count = group.TriCount });
                    }
                }

                meshes.Add(new
                {
                    index = i,
                    name = Str(mesh.Name),
                    vertex_count = vertexCount,
                    triangle_count = triangleCount,
                    material_bindings = materialNames,
                    bone_bindings = boneNames,
                    groups,
                });
            }
            }

            var report = new
            {
                source = inputPath,
                materials,
                skeletons,
                meshes,
                skeleton_only = skeletonOnly,
            };
            Directory.CreateDirectory(Path.GetDirectoryName(outputPath)!);
            File.WriteAllText(outputPath, JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
            Console.WriteLine($"wrote {outputPath}: {info.MeshCount} meshes, {info.SkeletonCount} skeletons, {info.MaterialCount} materials");
            return 0;
        }
        finally
        {
            GrannyFreeFile(file);
        }
    }
}
