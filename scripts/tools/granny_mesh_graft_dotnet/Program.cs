using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;

internal static partial class Program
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

    // granny_mesh_binding in AoE3's granny2.dll (2.11.9.1, x86) is 36 bytes:
    // no ExtendedData member. Measured 2026-08-21 by stride probe over a
    // 19-binding mesh (only 36 yields a valid bone name at every element;
    // 40..64 all land on garbage). Using 44 (with Variant) crashes on any
    // mesh with >1 binding and silently overruns on write.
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
    private static extern void GrannyGetDataTreeFromFile(IntPtr file, out Variant dataTree);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern uint GrannyGetFileTypeTag(IntPtr file);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyBeginFileDataTreeWriting(
        IntPtr rootObjectType,
        IntPtr rootObject,
        int defaultTypeSectionIndex,
        int defaultObjectSectionIndex);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    [return: MarshalAs(UnmanagedType.I1)]
    private static extern bool GrannyWriteDataTreeToFile(
        IntPtr writer,
        uint fileTypeTag,
        IntPtr platformMagicValue,
        string fileName,
        int fileSectionCount);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyEndFileDataTreeWriting(IntPtr writer);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyFreeFile(IntPtr file);

    [DllImport("kernel32.dll", CharSet = CharSet.Ansi, SetLastError = true)]
    private static extern IntPtr GetModuleHandle(string moduleName);

    [DllImport("kernel32.dll", CharSet = CharSet.Ansi, SetLastError = true)]
    private static extern IntPtr GetProcAddress(IntPtr module, string procedureName);

    private static IntPtr PtrAt(IntPtr array, int index) =>
        Marshal.ReadIntPtr(array, checked(index * IntPtr.Size));

    private static string Str(IntPtr value) =>
        value == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(value) ?? "";

    private static string Sha256(string path)
    {
        using FileStream stream = File.OpenRead(path);
        return Convert.ToHexString(SHA256.HashData(stream));
    }

    private static void RequireMeshContract(string label, FileInfo info)
    {
        if (info.MeshCount < 1 || info.Meshes == IntPtr.Zero)
            throw new InvalidDataException($"{label} must contain at least one mesh; found {info.MeshCount}.");
        if (info.VertexDataCount != info.MeshCount || info.VertexDatas == IntPtr.Zero)
            throw new InvalidDataException($"{label} vertex-data count must equal mesh count; found {info.VertexDataCount}/{info.MeshCount}.");
        if (info.TriTopologyCount != info.MeshCount || info.TriTopologies == IntPtr.Zero)
            throw new InvalidDataException($"{label} topology count must equal mesh count; found {info.TriTopologyCount}/{info.MeshCount}.");
    }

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
        if (IsSingleMode(args)) return RunSingle(args);
        bool copySkeleton = args.Contains("--skeleton", StringComparer.Ordinal);
        if (copySkeleton) args = args.Where(arg => arg != "--skeleton").ToArray();
        if (args.Length != 3 && args.Length != 4 && args.Length != 5)
        {
            Console.Error.WriteLine("Usage: granny_mesh_graft_dotnet template.gr2 donor.gr2 output.gr2 [--skinned name:index,...] [--skeleton]");
            Console.Error.WriteLine("       granny_mesh_graft_dotnet host.gr2 donor.gr2 out.gr2 --single HOST_MESH DONOR_MESH [x,y,z donor_positions.bin]");
            return 1;
        }

        // --skinned mode: template meshes are matched to donor meshes by an explicit
        // donor-name -> template-index map (template mesh names may be duplicated,
        // e.g. official damaged GR2s use 3x "Combined"). Each donor mesh may carry
        // MULTI-bone skin bindings; the whole binding array is grafted with the
        // geometry, and every donor binding bone name must exist in the template
        // skeleton. Default mode (no flag) keeps the proven rigid name-matched path.
        Dictionary<int, string>? skinnedMap = null;
        if (args.Length >= 4)
        {
            string mapText;
            if (args[3] == "--skinned" && args.Length == 5)
            {
                mapText = args[4];
            }
            else if (args.Length == 4 && args[3].StartsWith("--skinned ", StringComparison.Ordinal))
            {
                mapText = args[3].Substring("--skinned ".Length);
            }
            else
            {
                Console.Error.WriteLine("Unknown arguments; expected --skinned name:index,...");
                return 1;
            }
            skinnedMap = new Dictionary<int, string>();
            foreach (string pair in mapText.Split(',', StringSplitOptions.RemoveEmptyEntries))
            {
                string[] halves = pair.Split(':');
                if (halves.Length != 2 || !int.TryParse(halves[1], out int templateIndex))
                    throw new InvalidDataException($"Bad --skinned pair: {pair}");
                skinnedMap[templateIndex] = halves[0];
            }
        }

        string templatePath = Path.GetFullPath(args[0]);
        string donorPath = Path.GetFullPath(args[1]);
        string outputPath = Path.GetFullPath(args[2]);
        if (!File.Exists(templatePath)) throw new FileNotFoundException("Template GR2 is missing.", templatePath);
        if (!File.Exists(donorPath)) throw new FileNotFoundException("Donor GR2 is missing.", donorPath);
        if (File.Exists(outputPath)) throw new IOException($"Output already exists: {outputPath}");
        Directory.CreateDirectory(Path.GetDirectoryName(outputPath)!);

        IntPtr templateFile = GrannyReadEntireFile(templatePath);
        if (templateFile == IntPtr.Zero) throw new InvalidDataException("GrannyReadEntireFile failed for template.");
        IntPtr donorFile = GrannyReadEntireFile(donorPath);
        if (donorFile == IntPtr.Zero)
        {
            GrannyFreeFile(templateFile);
            throw new InvalidDataException("GrannyReadEntireFile failed for donor.");
        }

        try
        {
            IntPtr templateInfoAddress = GrannyGetFileInfo(templateFile);
            IntPtr donorInfoAddress = GrannyGetFileInfo(donorFile);
            var templateInfo = Marshal.PtrToStructure<FileInfo>(templateInfoAddress);
            var donorInfo = Marshal.PtrToStructure<FileInfo>(donorInfoAddress);
            RequireMeshContract("Template", templateInfo);
            RequireMeshContract("Donor", donorInfo);
            if (templateInfo.MeshCount != donorInfo.MeshCount)
                throw new InvalidDataException($"Template/donor mesh counts differ: {templateInfo.MeshCount}/{donorInfo.MeshCount}.");

            var donorMeshes = new Dictionary<string, (IntPtr Address, Mesh Mesh)>(StringComparer.Ordinal);
            for (int index = 0; index < donorInfo.MeshCount; index++)
            {
                IntPtr address = PtrAt(donorInfo.Meshes, index);
                var mesh = Marshal.PtrToStructure<Mesh>(address);
                string name = Str(mesh.Name);
                if (!donorMeshes.TryAdd(name, (address, mesh)))
                    throw new InvalidDataException($"Duplicate donor mesh name: {name}");
            }

            var grafts = new List<object>();
            if (skinnedMap != null)
            {
                // --- skinned mode: index-mapped, multi-bone bindings grafted wholesale ---
                var templateBoneNames = new HashSet<string>(StringComparer.Ordinal);
                for (int s = 0; s < templateInfo.SkeletonCount; s++)
                {
                    var skeleton = Marshal.PtrToStructure<Skeleton>(PtrAt(templateInfo.Skeletons, s));
                    for (int b = 0; b < skeleton.BoneCount; b++)
                    {
                        var bone = Marshal.PtrToStructure<Bone>(IntPtr.Add(skeleton.Bones, b * Marshal.SizeOf<Bone>()));
                        templateBoneNames.Add(Str(bone.Name));
                    }
                }
                if (copySkeleton)
                {
                    if (templateInfo.SkeletonCount != donorInfo.SkeletonCount)
                        throw new InvalidDataException("Skeleton object count changed.");
                    for (int s = 0; s < templateInfo.SkeletonCount; s++)
                    {
                        IntPtr templateSkeletonAddress = PtrAt(templateInfo.Skeletons, s);
                        var templateSkeleton = Marshal.PtrToStructure<Skeleton>(templateSkeletonAddress);
                        var donorSkeleton = Marshal.PtrToStructure<Skeleton>(PtrAt(donorInfo.Skeletons, s));
                        if (templateSkeleton.BoneCount != donorSkeleton.BoneCount)
                            throw new InvalidDataException("Skeleton bone count changed.");
                        for (int b = 0; b < templateSkeleton.BoneCount; b++)
                        {
                            IntPtr templateBoneAddress = IntPtr.Add(templateSkeleton.Bones, b * Marshal.SizeOf<Bone>());
                            var templateBone = Marshal.PtrToStructure<Bone>(templateBoneAddress);
                            IntPtr donorBoneAddress = IntPtr.Zero;
                            Bone donorBone = default;
                            for (int d = 0; d < donorSkeleton.BoneCount; d++)
                            {
                                IntPtr candidateAddress = IntPtr.Add(donorSkeleton.Bones, d * Marshal.SizeOf<Bone>());
                                var candidate = Marshal.PtrToStructure<Bone>(candidateAddress);
                                if (Str(candidate.Name) != Str(templateBone.Name)) continue;
                                donorBoneAddress = candidateAddress;
                                donorBone = candidate;
                                break;
                            }
                            if (donorBoneAddress == IntPtr.Zero)
                                throw new InvalidDataException("Donor skeleton is missing bone " + Str(templateBone.Name));
                            templateBone.Transform = donorBone.Transform;
                            templateBone.InverseWorld4x4 = donorBone.InverseWorld4x4.ToArray();
                            Marshal.StructureToPtr(templateBone, templateBoneAddress, false);
                        }
                    }
                }
                if (skinnedMap.Count != templateInfo.MeshCount)
                    throw new InvalidDataException($"--skinned map covers {skinnedMap.Count} meshes but template has {templateInfo.MeshCount}.");
                for (int index = 0; index < templateInfo.MeshCount; index++)
                {
                    if (!skinnedMap.TryGetValue(index, out string? donorName))
                        throw new InvalidDataException($"--skinned map has no entry for template mesh index {index}.");
                    if (!donorMeshes.TryGetValue(donorName, out var donorEntry))
                        throw new InvalidDataException($"Donor is missing mapped mesh: {donorName}");
                    IntPtr templateMeshAddress = PtrAt(templateInfo.Meshes, index);
                    var templateMesh = Marshal.PtrToStructure<Mesh>(templateMeshAddress);
                    var donorMesh = donorEntry.Mesh;
                    if (donorMesh.BoneBindingCount < 1 || donorMesh.BoneBindings == IntPtr.Zero)
                        throw new InvalidDataException($"Donor mesh {donorName} has no bone bindings.");
                    var donorBindingNames = new List<string>();
                    for (int b = 0; b < donorMesh.BoneBindingCount; b++)
                    {
                        var binding = Marshal.PtrToStructure<BoneBinding>(IntPtr.Add(donorMesh.BoneBindings, b * Marshal.SizeOf<BoneBinding>()));
                        string boneName = Str(binding.BoneName);
                        if (!templateBoneNames.Contains(boneName))
                            throw new InvalidDataException($"Donor mesh {donorName} binds to bone '{boneName}' which is absent from the template skeleton.");
                        donorBindingNames.Add(boneName);
                    }

                    // Template keeps file/skeleton/material/mesh-name objects; donor
                    // contributes geometry AND its skin bindings (vertex weight indices
                    // reference the mesh-local binding order, which moves with them).
                    templateMesh.PrimaryVertexData = donorMesh.PrimaryVertexData;
                    templateMesh.MorphTargetCount = donorMesh.MorphTargetCount;
                    templateMesh.MorphTargets = donorMesh.MorphTargets;
                    templateMesh.PrimaryTopology = donorMesh.PrimaryTopology;
                    templateMesh.BoneBindingCount = donorMesh.BoneBindingCount;
                    templateMesh.BoneBindings = donorMesh.BoneBindings;
                    Marshal.StructureToPtr(templateMesh, templateMeshAddress, false);
                    grafts.Add(new
                    {
                        template_mesh_index = index,
                        template_mesh = Str(templateMesh.Name),
                        donor_mesh = donorName,
                        donor_bone_bindings = donorBindingNames,
                    });
                }
            }
            else
            {
            for (int index = 0; index < templateInfo.MeshCount; index++)
            {
                IntPtr templateMeshAddress = PtrAt(templateInfo.Meshes, index);
                var templateMesh = Marshal.PtrToStructure<Mesh>(templateMeshAddress);
                string templateMeshName = Str(templateMesh.Name);
                if (!donorMeshes.TryGetValue(templateMeshName, out var donorEntry))
                    throw new InvalidDataException($"Donor is missing template mesh: {templateMeshName}");
                var donorMesh = donorEntry.Mesh;
                if (templateMesh.BoneBindingCount != 1 || templateMesh.BoneBindings == IntPtr.Zero)
                    throw new InvalidDataException($"Template mesh {templateMeshName} must have exactly one bone binding.");
                if (donorMesh.BoneBindingCount != 1 || donorMesh.BoneBindings == IntPtr.Zero)
                    throw new InvalidDataException($"Donor mesh {templateMeshName} must have exactly one bone binding.");

                var donorBoneBinding = Marshal.PtrToStructure<BoneBinding>(donorMesh.BoneBindings);
                var templateBoneBinding = Marshal.PtrToStructure<BoneBinding>(templateMesh.BoneBindings);
                string templateBoneName = Str(templateBoneBinding.BoneName);
                string donorBoneName = Str(donorBoneBinding.BoneName);
                if (!string.Equals(templateBoneName, donorBoneName, StringComparison.Ordinal))
                    throw new InvalidDataException($"Bone binding mismatch for {templateMeshName}: {templateBoneName}/{donorBoneName}");

                // Keep every file-, model-, skeleton-, material-, mesh-name-, and binding-level
                // object from the official template. Only the matching donor geometry payload is grafted.
                templateMesh.PrimaryVertexData = donorMesh.PrimaryVertexData;
                templateMesh.MorphTargetCount = donorMesh.MorphTargetCount;
                templateMesh.MorphTargets = donorMesh.MorphTargets;
                templateMesh.PrimaryTopology = donorMesh.PrimaryTopology;
                Marshal.StructureToPtr(templateMesh, templateMeshAddress, false);

                // The template binding name and SDK-owned triangle metadata remain authoritative;
                // only its conservative bounds expand to cover the donor geometry.
                templateBoneBinding.OBBMin = donorBoneBinding.OBBMin.ToArray();
                templateBoneBinding.OBBMax = donorBoneBinding.OBBMax.ToArray();
                Marshal.StructureToPtr(templateBoneBinding, templateMesh.BoneBindings, false);
                grafts.Add(new
                {
                    template_mesh = templateMeshName,
                    template_bone_binding = templateBoneName,
                    donor_mesh = templateMeshName,
                    donor_bone_binding = donorBoneName,
                    donor_obb_min = donorBoneBinding.OBBMin,
                    donor_obb_max = donorBoneBinding.OBBMax,
                });
            }
            }

            // Keep the top-level inventories internally consistent with the grafted mesh.
            templateInfo.VertexDataCount = donorInfo.VertexDataCount;
            templateInfo.VertexDatas = donorInfo.VertexDatas;
            templateInfo.TriTopologyCount = donorInfo.TriTopologyCount;
            templateInfo.TriTopologies = donorInfo.TriTopologies;
            Marshal.StructureToPtr(templateInfo, templateInfoAddress, false);

            GrannyGetDataTreeFromFile(templateFile, out Variant root);
            if (root.Type == IntPtr.Zero || root.Object == IntPtr.Zero)
                throw new InvalidDataException("Template data tree has a null root.");

            uint fileTypeTag = GrannyGetFileTypeTag(templateFile);
            IntPtr platformMagicValue = GetThisPlatformMagicValue();
            IntPtr writer = GrannyBeginFileDataTreeWriting(root.Type, root.Object, 0, 0);
            if (writer == IntPtr.Zero)
                throw new InvalidOperationException("GrannyBeginFileDataTreeWriting failed.");

            bool wrote;
            try
            {
                wrote = GrannyWriteDataTreeToFile(
                    writer,
                    fileTypeTag,
                    platformMagicValue,
                    outputPath,
                    GrannyStandardSectionCount);
            }
            finally
            {
                GrannyEndFileDataTreeWriting(writer);
            }
            if (!wrote || !File.Exists(outputPath))
                throw new IOException("GrannyWriteDataTreeToFile failed.");

            byte[] magic = File.ReadAllBytes(outputPath).Take(4).ToArray();
            string magicHex = Convert.ToHexString(magic);
            if (magicHex != "29DE6CC0")
                throw new InvalidDataException($"Unexpected GR2 magic: {magicHex}");

            var report = new
            {
                template = templatePath,
                template_sha256 = Sha256(templatePath),
                donor = donorPath,
                donor_sha256 = Sha256(donorPath),
                output = outputPath,
                output_bytes = new System.IO.FileInfo(outputPath).Length,
                output_sha256 = Sha256(outputPath),
                file_type_tag = $"0x{fileTypeTag:X8}",
                grafts,
                result = "OK"
            };
            Console.WriteLine(JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
            return 0;
        }
        finally
        {
            GrannyFreeFile(donorFile);
            GrannyFreeFile(templateFile);
        }
    }
}
