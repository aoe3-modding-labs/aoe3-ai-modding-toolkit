using System.Runtime.InteropServices;
using System.Text.Json;

// Dumps granny_vertex_data component lists from an AoE3 DE GR2 via the
// official 32-bit granny2.dll. Used to verify whether a mesh carries
// tangent vectors (e.g. after a 3ds Max Granny Exporter settings fix).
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

    // x86 granny_vertex_data prefix. The raw name count is retained for
    // diagnostics; authoritative component names come from VertexType because
    // the legacy VertexComponentNames table is not valid for every input.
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

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern IntPtr GrannyReadEntireFile(string fileName);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyGetFileInfo(IntPtr file);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyFreeFile(IntPtr file);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern int GrannyGetTotalObjectSize(IntPtr type);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern int GrannyGetMeshVertexCount(IntPtr mesh);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyCopyMeshVertices(IntPtr mesh, IntPtr vertexType, IntPtr destination);

    [DllImport("kernel32", CharSet = CharSet.Ansi)]
    private static extern IntPtr GetModuleHandle(string name);

    [DllImport("kernel32", CharSet = CharSet.Ansi)]
    private static extern IntPtr GetProcAddress(IntPtr module, string name);

    private static IntPtr PtrAt(IntPtr array, int index) =>
        Marshal.ReadIntPtr(array, index * IntPtr.Size);

    [DllImport("kernel32.dll")]
    private static extern bool IsBadReadPtr(IntPtr ptr, UIntPtr size);

    private static string Str(IntPtr value) =>
        value == IntPtr.Zero || IsBadReadPtr(value, (UIntPtr)1) ? "" : Marshal.PtrToStringAnsi(value) ?? "";

    internal sealed record VertexMember(int Kind, string Name, int Width, int Offset, int UnitSize);
    internal sealed record VertexFormat(List<VertexMember> Members, int Stride);

    internal static VertexFormat ReadVertexFormat(IntPtr type, int sdkSize)
    {
        if (type == IntPtr.Zero) throw new InvalidDataException("Null vertex type");
        var members = new List<VertexMember>();
        int offset = 0;
        for (int index = 0; index < 64; index++)
        {
            IntPtr definition = IntPtr.Add(type, index * 32);
            int kind = Marshal.ReadInt32(definition);
            if (kind == 0)
            {
                if (members.Count == 0) throw new InvalidDataException("Empty vertex type");
                if (sdkSize != offset)
                    throw new InvalidDataException($"Vertex layout mismatch: calculated {offset}, SDK {sdkSize}");
                return new VertexFormat(members, offset);
            }

            string name = Str(Marshal.ReadIntPtr(definition, 4));
            int width = Marshal.ReadInt32(definition, 12);
            if (name.Length == 0) throw new InvalidDataException($"Unreadable vertex member name at index {index}");
            if (width <= 0 || width > 1024) throw new InvalidDataException($"Invalid vertex member width {width}: {name}");
            int unitSize = kind switch
            {
                10 or 19 or 20 => 4,
                11 or 12 or 13 or 14 => 1,
                15 or 16 or 17 or 18 or 21 => 2,
                _ => throw new InvalidDataException($"Unsupported vertex member kind {kind}: {name}")
            };
            members.Add(new VertexMember(kind, name, width, offset, unitSize));
            offset = checked(offset + unitSize * width);
        }
        throw new InvalidDataException("Unterminated vertex type");
    }

    internal static (float[] Min, float[] Max)? ReadPositionBounds(
        IntPtr vertices, int vertexCount, int stride, int positionOffset)
    {
        if (vertexCount < 0) throw new InvalidDataException($"Invalid vertex count {vertexCount}");
        if (vertexCount == 0) return null;
        if (vertices == IntPtr.Zero) throw new InvalidDataException("Null vertex buffer");
        if (positionOffset < 0 || stride < positionOffset + 12)
            throw new InvalidDataException($"Invalid position layout: stride {stride}, offset {positionOffset}");

        float minX = float.MaxValue, minY = float.MaxValue, minZ = float.MaxValue;
        float maxX = float.MinValue, maxY = float.MinValue, maxZ = float.MinValue;
        bool found = false;
        int count = Math.Min(vertexCount, 500000);
        for (int index = 0; index < count; index++)
        {
            IntPtr value = IntPtr.Add(vertices, index * stride + positionOffset);
            float x = Marshal.PtrToStructure<float>(value);
            float y = Marshal.PtrToStructure<float>(IntPtr.Add(value, 4));
            float z = Marshal.PtrToStructure<float>(IntPtr.Add(value, 8));
            if (float.IsNaN(x) || float.IsNaN(y) || float.IsNaN(z)) continue;
            minX = Math.Min(minX, x); maxX = Math.Max(maxX, x);
            minY = Math.Min(minY, y); maxY = Math.Max(maxY, y);
            minZ = Math.Min(minZ, z); maxZ = Math.Max(maxZ, z);
            found = true;
        }
        return found ? (new[] { minX, minY, minZ }, new[] { maxX, maxY, maxZ }) : null;
    }

    private static (float[] Min, float[] Max)? ReadConvertedPositionBounds(
        FileInfo info, IntPtr vertexData, int vertexCount)
    {
        IntPtr mesh = IntPtr.Zero;
        for (int index = 0; index < info.MeshCount; index++)
        {
            IntPtr candidate = PtrAt(info.Meshes, index);
            if (Marshal.ReadIntPtr(candidate, 4) == vertexData)
            {
                mesh = candidate;
                break;
            }
        }
        if (mesh == IntPtr.Zero) throw new InvalidDataException("Cannot match VertexData to a mesh");
        if (GrannyGetMeshVertexCount(mesh) != vertexCount)
            throw new InvalidDataException("Mesh and VertexData vertex counts differ");

        IntPtr export = GetProcAddress(GetModuleHandle(GrannyDll), "GrannyP3VertexType");
        if (export == IntPtr.Zero) throw new InvalidDataException("GrannyP3VertexType export missing");
        IntPtr positionType = Marshal.ReadIntPtr(export);
        IntPtr buffer = Marshal.AllocHGlobal(Math.Max(vertexCount, 1) * 12);
        try
        {
            GrannyCopyMeshVertices(mesh, positionType, buffer);
            return ReadPositionBounds(buffer, vertexCount, 12, 0);
        }
        finally
        {
            Marshal.FreeHGlobal(buffer);
        }
    }

    private static int Main(string[] args)
    {
        if (IntPtr.Size != 4)
        {
            Console.Error.WriteLine("Run as x86.");
            return 2;
        }
        bool countsOnly = args.Length == 2
            && args[0].Equals("--counts-only", StringComparison.OrdinalIgnoreCase);
        if ((!countsOnly && args.Length != 1) || (countsOnly && args.Length != 2))
        {
            Console.Error.WriteLine(
                "Usage: granny_vertex_component_dump_dotnet [--counts-only] input.gr2");
            return 1;
        }

        string source = Path.GetFullPath(args[countsOnly ? 1 : 0]);        IntPtr file = GrannyReadEntireFile(source);
        if (file == IntPtr.Zero)
        {
            Console.Error.WriteLine("GrannyReadEntireFile failed.");
            return 3;
        }

        try
        {
            var info = Marshal.PtrToStructure<FileInfo>(GrannyGetFileInfo(file));
            Console.Error.WriteLine(
                $"counts: textures={info.TextureCount} materials={info.MaterialCount} " +
                $"skeletons={info.SkeletonCount} meshes={info.MeshCount} models={info.ModelCount} " +
                $"vertexDatas={info.VertexDataCount} animations={info.AnimationCount}");
            var vertexDatas = new List<object>();
            for (int i = 0; i < info.VertexDataCount; i++)
            {
                IntPtr vdPtr = PtrAt(info.VertexDatas, i);
                var vd = Marshal.PtrToStructure<VertexData>(vdPtr);
                var components = new List<string>();
                int nameCount = vd.VertexComponentNameCount;
                Console.Error.WriteLine($"vd[{i}]: vertexCount={vd.VertexCount} nameCount={nameCount} namesPtr=0x{vd.VertexComponentNames.ToInt32():X8}");
                VertexFormat? format = null;
                if (!countsOnly)
                {
                    format = ReadVertexFormat(vd.VertexType, GrannyGetTotalObjectSize(vd.VertexType));
                    components.AddRange(format.Members.Select(member => member.Name));
                }
                bool hasTangent = components.Any(c =>
                    c.Equals("Tangent", StringComparison.OrdinalIgnoreCase));
                bool hasBinormal = components.Any(c =>
                    c.Equals("Binormal", StringComparison.OrdinalIgnoreCase)
                    || c.Equals("Bitangent", StringComparison.OrdinalIgnoreCase));
                vertexDatas.Add(new
                {
                    index = i,
                    vertex_count = vd.VertexCount,
                    component_count = components.Count,
                    components,
                    has_tangent = hasTangent,
                    has_binormal = hasBinormal,
                });

                if (countsOnly)
                {
                    continue;
                }

                try
                {
                    var bounds = ReadConvertedPositionBounds(info, vdPtr, vd.VertexCount);
                    if (bounds is null)
                    {
                        Console.Error.WriteLine($"vd[{i}] bbox unavailable");
                    }
                    else
                    {
                        float[] min = bounds.Value.Min;
                        float[] max = bounds.Value.Max;
                        Console.Error.WriteLine(
                            $"vd[{i}] bbox min=({min[0]:F2},{min[1]:F2},{min[2]:F2}) max=({max[0]:F2},{max[1]:F2},{max[2]:F2})");
                    }
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine($"vd[{i}] bbox error: {ex.Message}");
                }
            }

            Console.WriteLine(JsonSerializer.Serialize(
                new
                {
                    source,
                    vertex_data_count = info.VertexDataCount,
                    mesh_count = info.MeshCount,
                    vertex_datas = vertexDatas,
                },
                new JsonSerializerOptions { WriteIndented = true }));
            return 0;
        }
        finally
        {
            GrannyFreeFile(file);
        }
    }
}
