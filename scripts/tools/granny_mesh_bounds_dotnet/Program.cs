using System.Runtime.InteropServices;
using System.Text.Json;

internal static class Program
{
    const string GrannyDll = "granny2.dll";
    [StructLayout(LayoutKind.Sequential)] struct Variant { public IntPtr Type, Object; }
    [StructLayout(LayoutKind.Sequential)] struct FileInfo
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
    [DllImport(GrannyDll, CallingConvention=CallingConvention.StdCall, CharSet=CharSet.Ansi)] static extern IntPtr GrannyReadEntireFile(string path);
    [DllImport(GrannyDll, CallingConvention=CallingConvention.StdCall)] static extern IntPtr GrannyGetFileInfo(IntPtr file);
    [DllImport(GrannyDll, CallingConvention=CallingConvention.StdCall)] static extern void GrannyFreeFile(IntPtr file);
    [DllImport(GrannyDll, CallingConvention=CallingConvention.StdCall)] static extern int GrannyGetMeshVertexCount(IntPtr mesh);
    [DllImport(GrannyDll, CallingConvention=CallingConvention.StdCall)] static extern void GrannyCopyMeshVertices(IntPtr mesh, IntPtr vertexType, IntPtr destination);
    [DllImport(GrannyDll, CallingConvention=CallingConvention.StdCall)] static extern int GrannyGetMeshIndexCount(IntPtr mesh);
    [DllImport(GrannyDll, CallingConvention=CallingConvention.StdCall)] static extern int GrannyGetMeshTriangleCount(IntPtr mesh);
    [DllImport(GrannyDll, CallingConvention=CallingConvention.StdCall)] static extern int GrannyGetMeshBytesPerIndex(IntPtr mesh);
    [DllImport(GrannyDll, CallingConvention=CallingConvention.StdCall)] static extern void GrannyCopyMeshIndices(IntPtr mesh, int bytesPerIndex, IntPtr destination);
    [DllImport("kernel32", CharSet=CharSet.Ansi)] static extern IntPtr GetModuleHandle(string name);
    [DllImport("kernel32", CharSet=CharSet.Ansi)] static extern IntPtr GetProcAddress(IntPtr module, string name);

    static int Main(string[] args)
    {
        if (args.Length == 0 || IntPtr.Size != 4) return 2;
        var results = new List<object>();
        foreach (var input in args)
        {
            string path = Path.GetFullPath(input);
            IntPtr file = GrannyReadEntireFile(path);
            if (file == IntPtr.Zero) throw new Exception("GrannyReadEntireFile failed: " + path);
            try
            {
                var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
                IntPtr module = GetModuleHandle(GrannyDll);
                IntPtr export = GetProcAddress(module, "GrannyP3VertexType");
                if (export == IntPtr.Zero) throw new Exception("GrannyP3VertexType export missing");
                IntPtr p3Type = Marshal.ReadIntPtr(export);
                var meshes = new List<object>();
                for (int m = 0; m < info.MeshCount; m++)
                {
                    IntPtr mesh = Marshal.ReadIntPtr(info.Meshes, m * IntPtr.Size);
                    int count = GrannyGetMeshVertexCount(mesh);
                    IntPtr buffer = Marshal.AllocHGlobal(count * 12);
                    try
                    {
                        GrannyCopyMeshVertices(mesh, p3Type, buffer);
                        float[] xyz = new float[count * 3];
                        Marshal.Copy(buffer, xyz, 0, xyz.Length);
                        double[] lo = { double.PositiveInfinity, double.PositiveInfinity, double.PositiveInfinity };
                        double[] hi = { double.NegativeInfinity, double.NegativeInfinity, double.NegativeInfinity };
                        int nonFinite = 0;
                        for (int i = 0; i < count; i++)
                            for (int a = 0; a < 3; a++)
                            {
                                float value = xyz[i * 3 + a];
                                if (!float.IsFinite(value)) { nonFinite++; continue; }
                                lo[a] = Math.Min(lo[a], value); hi[a] = Math.Max(hi[a], value);
                            }
                        int indexCount = GrannyGetMeshIndexCount(mesh);
                        IntPtr indexBuffer = Marshal.AllocHGlobal(Math.Max(indexCount, 1) * 4);
                        int[] indices = new int[indexCount];
                        try { GrannyCopyMeshIndices(mesh, 4, indexBuffer); Marshal.Copy(indexBuffer, indices, 0, indexCount); }
                        finally { Marshal.FreeHGlobal(indexBuffer); }
                        int outOfRange = indices.Count(value => value < 0 || value >= count);
                        int degenerate = 0;
                        for (int i = 0; i + 2 < indices.Length; i += 3)
                            if (indices[i] == indices[i+1] || indices[i] == indices[i+2] || indices[i+1] == indices[i+2]) degenerate++;
                        // zero-vertex (anim-carrier placeholders) or all-non-finite meshes
                        // leave lo/hi at +-Infinity, which System.Text.Json cannot serialize
                        // -> emit nulls and let vertex_count / non_finite carry the verdict
                        bool noBounds = count == 0 || !double.IsFinite(lo[0]);
                        double[]? loOut = noBounds ? null : lo;
                        double[]? hiOut = noBounds ? null : hi;
                        meshes.Add(new { index=m, vertex_count=count, min=loOut, max=hiOut,
                            size=noBounds ? null : new[]{hi[0]-lo[0],hi[1]-lo[1],hi[2]-lo[2]}, non_finite=nonFinite,
                            index_count=indexCount, triangle_count=GrannyGetMeshTriangleCount(mesh),
                            source_bytes_per_index=GrannyGetMeshBytesPerIndex(mesh),
                            min_index=indices.Length>0?indices.Min():0, max_index=indices.Length>0?indices.Max():0,
                            out_of_range=outOfRange, degenerate_triangles=degenerate });
                    }
                    finally { Marshal.FreeHGlobal(buffer); }
                }
                results.Add(new { source=path, mesh_count=info.MeshCount, meshes });
            }
            finally { GrannyFreeFile(file); }
        }
        Console.WriteLine(JsonSerializer.Serialize(results, new JsonSerializerOptions { WriteIndented=true }));
        return 0;
    }
}
