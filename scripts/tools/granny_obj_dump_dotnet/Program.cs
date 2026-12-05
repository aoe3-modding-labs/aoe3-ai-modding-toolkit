using System.Globalization;
using System.Runtime.InteropServices;
using System.Text;

// Dump a GR2's meshes to OBJ (positions + normals + UVs + faces) for
// external preview and gate checks. Reuses the SDK call pattern proven in
// granny_mesh_bounds_dotnet / tmp_vertex_dump: GrannyCopyMeshVertices with an
// exported stock vertex type. Vertex layout: PNT (Position xyz + Normal xyz +
// UV uv) via name-matched members ("Position"/"Normal"/"TextureCoordinates0").
// GR2 raw coords are kept; callers map to their target frame.
//
// Optional third arg --bones switches to the diagnostic ".bobj" format
// (absorbed from the granny_bone_obj_dump variant): per mesh it writes
//   g <name>, b <bone-binding names...>, v lines, vb <dominant bone index>
// per vertex, and plain-index f lines (no vn/vt). Bone data is read via a
// custom vertex type {Position r32x3, BoneWeights normu8x4, BoneIndices u8x4};
// rigid meshes have no bone channels and Granny zero-fills them (= binding 0).
// Two-arg invocation is byte-identical to the pre---bones tool.

internal static class Program
{
    private const string GrannyDll = "granny2.dll";

    [StructLayout(LayoutKind.Sequential)]
    private struct Variant { public IntPtr Type; public IntPtr Object; }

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
        public IntPtr Name; public IntPtr PrimaryVertexData; public int MorphTargetCount; public IntPtr MorphTargets;
        public IntPtr PrimaryTopology; public int MaterialBindingCount; public IntPtr MaterialBindings;
        public int BoneBindingCount; public IntPtr BoneBindings; public Variant ExtendedData;
    }

    private const int BoneBindingStride = 36; // measured, see granny_mesh_contract_dump_dotnet

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern IntPtr GrannyReadEntireFile(string path);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyGetFileInfo(IntPtr file);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyFreeFile(IntPtr file);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern int GrannyGetMeshVertexCount(IntPtr mesh);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyCopyMeshVertices(IntPtr mesh, IntPtr vertexType, IntPtr destination);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern int GrannyGetMeshIndexCount(IntPtr mesh);
    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyCopyMeshIndices(IntPtr mesh, int bytesPerIndex, IntPtr destination);
    [DllImport("kernel32", CharSet = CharSet.Ansi)] private static extern IntPtr GetModuleHandle(string name);
    [DllImport("kernel32", CharSet = CharSet.Ansi)] private static extern IntPtr GetProcAddress(IntPtr module, string name);

    // granny_data_type_definition (granny.h 2.11.8, 32 bytes on x86):
    // {int32 Type; char* Name; void* ReferenceType; int32 ArrayWidth;
    //  int32 Extra[3]; uintaddrx Ignored}
    // member_type: GrannyReal32Member = 10, GrannyEndMember = 0.
    private const int Real32Member = 10;
    // --bones vertex type: GrannyUInt8Member = 12, GrannyNormalUInt8Member = 14.
    private const int UInt8Member = 12, NormalUInt8Member = 14;
    private const int BoneVertexStride = 12 + 4 + 4; // pos f32x3 + weights u8x4 + indices u8x4

    private static IntPtr BuildPtVertexType(out List<GCHandle> pins)
    {
        pins = new List<GCHandle>();
        byte[] buf = new byte[4 * 32];
        IntPtr posName = Marshal.StringToHGlobalAnsi("Position");
        IntPtr nrmName = Marshal.StringToHGlobalAnsi("Normal");
        IntPtr uvName = Marshal.StringToHGlobalAnsi("TextureCoordinates0");
        pins.Add(GCHandle.Alloc(buf, GCHandleType.Pinned));
        void WriteEntry(int idx, int type, IntPtr name, int width)
        {
            int o = idx * 32;
            BitConverter.GetBytes(type).CopyTo(buf, o);
            BitConverter.GetBytes(name.ToInt32()).CopyTo(buf, o + 4);
            BitConverter.GetBytes(width).CopyTo(buf, o + 12);
        }
        WriteEntry(0, Real32Member, posName, 3);
        WriteEntry(1, Real32Member, nrmName, 3);
        WriteEntry(2, Real32Member, uvName, 2);
        // entry 3 stays zeroed = GrannyEndMember terminator
        return pins[0].AddrOfPinnedObject();
    }

    private static IntPtr BuildBoneVertexType(List<GCHandle> pins)
    {
        byte[] buf = new byte[4 * 32];
        var handle = GCHandle.Alloc(buf, GCHandleType.Pinned);
        pins.Add(handle);
        void WriteEntry(int idx, int type, string name, int width)
        {
            IntPtr n = Marshal.StringToHGlobalAnsi(name);
            int o = idx * 32;
            BitConverter.GetBytes(type).CopyTo(buf, o);
            BitConverter.GetBytes(n.ToInt32()).CopyTo(buf, o + 4);
            BitConverter.GetBytes(width).CopyTo(buf, o + 12);
        }
        WriteEntry(0, Real32Member, "Position", 3);
        WriteEntry(1, NormalUInt8Member, "BoneWeights", 4);
        WriteEntry(2, UInt8Member, "BoneIndices", 4);
        // entry 3 stays zeroed = GrannyEndMember terminator
        return handle.AddrOfPinnedObject();
    }

    private static int Main(string[] args)
    {
        bool bones = args.Length == 3 && args[2] == "--bones";
        if (IntPtr.Size != 4 || args.Length < 2 || args.Length > 3 || (args.Length == 3 && !bones))
        { Console.Error.WriteLine("usage: objdump <in.gr2> <out.obj> [--bones]"); return 2; }
        IntPtr file = GrannyReadEntireFile(Path.GetFullPath(args[0]));
        if (file == IntPtr.Zero) { Console.Error.WriteLine("read failed"); return 1; }
        var pins = new List<GCHandle>();
        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            IntPtr ptType = BuildPtVertexType(out pins);
            IntPtr boneType = bones ? BuildBoneVertexType(pins) : IntPtr.Zero;

            var sb = new StringBuilder();
            var inv = CultureInfo.InvariantCulture;
            int vBase = 1;
            for (int m = 0; m < info.MeshCount; m++)
            {
                IntPtr mesh = Marshal.ReadIntPtr(info.Meshes, m * IntPtr.Size);
                string name = Marshal.PtrToStringAnsi(Marshal.ReadIntPtr(mesh)) ?? $"mesh{m}";
                int count = GrannyGetMeshVertexCount(mesh);
                int indexCount = GrannyGetMeshIndexCount(mesh);
                IntPtr ibuf = Marshal.AllocHGlobal(Math.Max(indexCount, 1) * 4);
                int[] indices = new int[indexCount];
                try { GrannyCopyMeshIndices(mesh, 4, ibuf); Marshal.Copy(ibuf, indices, 0, indexCount); }
                finally { Marshal.FreeHGlobal(ibuf); }

                sb.AppendLine($"g {name}");
                if (bones)
                {
                    var meshDef = Marshal.PtrToStructure<Mesh>(mesh);
                    var boneNames = new List<string>();
                    for (int b = 0; b < meshDef.BoneBindingCount; b++)
                        boneNames.Add(Marshal.PtrToStringAnsi(Marshal.ReadIntPtr(meshDef.BoneBindings + b * BoneBindingStride)) ?? "?");
                    sb.AppendLine("b " + string.Join(' ', boneNames));
                    byte[] raw = new byte[count * BoneVertexStride];
                    IntPtr buffer = Marshal.AllocHGlobal(Math.Max(1, raw.Length));
                    try { GrannyCopyMeshVertices(mesh, boneType, buffer); Marshal.Copy(buffer, raw, 0, raw.Length); }
                    finally { Marshal.FreeHGlobal(buffer); }
                    for (int v = 0; v < count; v++)
                    {
                        int o = v * BoneVertexStride;
                        float x = BitConverter.ToSingle(raw, o), y = BitConverter.ToSingle(raw, o + 4), z = BitConverter.ToSingle(raw, o + 8);
                        sb.AppendLine(string.Format(inv, "v {0} {1} {2}", x, y, z));
                    }
                    for (int v = 0; v < count; v++)
                    {
                        int o = v * BoneVertexStride;
                        int best = 0, bw = -1;
                        for (int k = 0; k < 4; k++) { int w = raw[o + 12 + k]; if (w > bw) { bw = w; best = raw[o + 16 + k]; } }
                        if (best >= Math.Max(1, boneNames.Count)) { Console.Error.WriteLine($"mesh {name} vertex {v}: bone index {best} >= bindings {boneNames.Count}"); return 3; }
                        sb.AppendLine($"vb {best}");
                    }
                    for (int i = 0; i + 2 < indices.Length; i += 3)
                        sb.AppendLine($"f {indices[i] + vBase} {indices[i + 1] + vBase} {indices[i + 2] + vBase}");
                }
                else
                {
                    IntPtr buffer = Marshal.AllocHGlobal(count * 32); // PNT = 8 floats
                    float[] pt;
                    try
                    {
                        GrannyCopyMeshVertices(mesh, ptType, buffer);
                        pt = new float[count * 8];
                        Marshal.Copy(buffer, pt, 0, pt.Length);
                    }
                    finally { Marshal.FreeHGlobal(buffer); }
                    for (int v = 0; v < count; v++)
                        sb.AppendLine(string.Format(inv, "v {0} {1} {2}", pt[v * 8], pt[v * 8 + 1], pt[v * 8 + 2]));
                    for (int v = 0; v < count; v++)
                        sb.AppendLine(string.Format(inv, "vn {0} {1} {2}", pt[v * 8 + 3], pt[v * 8 + 4], pt[v * 8 + 5]));
                    for (int v = 0; v < count; v++)
                        sb.AppendLine(string.Format(inv, "vt {0} {1}", pt[v * 8 + 6], 1.0f - pt[v * 8 + 7]));
                    for (int i = 0; i + 2 < indices.Length; i += 3)
                        sb.AppendLine($"f {indices[i] + vBase}/{indices[i] + vBase} {indices[i + 1] + vBase}/{indices[i + 1] + vBase} {indices[i + 2] + vBase}/{indices[i + 2] + vBase}");
                }
                vBase += count;
            }
            File.WriteAllText(args[1], sb.ToString());
            Console.WriteLine($"wrote {args[1]} meshes={info.MeshCount}");
            return 0;
        }
        finally { GrannyFreeFile(file); }
    }
}
