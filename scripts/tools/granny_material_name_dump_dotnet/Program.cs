using System.Runtime.InteropServices;
using System.Text.Json;

// granny_material_name_dump_dotnet: dump a GR2's embedded texture table and
// material list, including the material graph layer the engine actually reads
// (材质双轨教训 2026-09-13: sidecar 只是覆盖层，内嵌图的着色器/贴图才是引擎底线).
// Per material: name, map_count (proven struct read) + type-tree driven
// shader_name ("Shader Name" in ExtendedData), es_effect_name (legacy
// ESEffectName override marker, e.g. bumpspec_mask) and the embedded map chain
// (usage / leaf material name / texture FromFileName).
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
    private struct Texture
    {
        public IntPtr FromFileName;
        public int TextureType;
        public int Width;
        public int Height;
        public int Encoding;
        public int SubFormat;
        public int Layout;
        public int ImageCount;
        public IntPtr Images;
        public Variant ExtendedData;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Material
    {
        public IntPtr Name;
        public int MapCount;
        public IntPtr Maps;
        public Variant ExtendedData;
    }

    private sealed record Member(int Kind, string Name, IntPtr RefType, int Width, int Offset, int UnitSize);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern IntPtr GrannyReadEntireFile(string fileName);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern IntPtr GrannyGetFileInfo(IntPtr file);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern void GrannyFreeFile(IntPtr file);

    [DllImport(GrannyDll, CallingConvention = CallingConvention.StdCall)]
    private static extern int GrannyGetTotalObjectSize(IntPtr type);

    [DllImport("kernel32.dll", CharSet = CharSet.Ansi, SetLastError = true)]
    private static extern IntPtr GetModuleHandle(string moduleName);

    [DllImport("kernel32.dll", CharSet = CharSet.Ansi, SetLastError = true)]
    private static extern IntPtr GetProcAddress(IntPtr module, string procedureName);

    private static IntPtr PtrAt(IntPtr array, int index) =>
        Marshal.ReadIntPtr(array, checked(index * IntPtr.Size));

    private static string Str(IntPtr value) =>
        value == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(value) ?? "";

    // Type-tree walk (same layout math as granny_mesh_graft_dotnet /
    // inspect_anim_metadata): 32-byte data_type_definition entries, kinds per
    // granny2.dll 2.11.9.1 x86. Throws on layout mismatch — callers catch.
    private static List<Member> Members(IntPtr type)
    {
        if (type == IntPtr.Zero) throw new InvalidDataException("Null type");
        var list = new List<Member>(); int offset = 0;
        for (int i = 0; i < 256; i++)
        {
            IntPtr def = IntPtr.Add(type, i * 32);
            int kind = Marshal.ReadInt32(def);
            if (kind == 0)
            {
                int sdkSize = GrannyGetTotalObjectSize(type);
                if (sdkSize != offset) throw new InvalidDataException($"Type layout mismatch: calculated {offset}, SDK {sdkSize}");
                return list;
            }
            string name = Str(Marshal.ReadIntPtr(def, 4));
            IntPtr refType = Marshal.ReadIntPtr(def, 8);
            int width = Marshal.ReadInt32(def, 12);
            if (width < 0 || width > 1000) throw new InvalidDataException("Invalid array width");
            int unitSize = kind switch
            {
                1 => GrannyGetTotalObjectSize(refType),
                2 or 8 or 22 => 4,
                3 or 4 or 5 => 8,
                7 => 12,
                9 => 68,
                10 or 19 or 20 => 4,
                11 or 12 or 13 or 14 => 1,
                15 or 16 or 17 or 18 or 21 => 2,
                _ => throw new InvalidDataException($"Unsupported kind {kind}: {name}")
            };
            list.Add(new Member(kind, name, refType, Math.Max(1, width), offset, unitSize));
            offset += unitSize * Math.Max(1, width);
        }
        throw new InvalidDataException("Unterminated type");
    }

    private static IntPtr RootType()
    {
        IntPtr p = GetProcAddress(GetModuleHandle(GrannyDll), "GrannyFileInfoType");
        if (p == IntPtr.Zero) throw new InvalidDataException("Missing SDK type");
        int first = Marshal.ReadInt32(p);
        p = first >= 0 && first <= 35 ? p : Marshal.ReadIntPtr(p);
        if (Str(Marshal.ReadIntPtr(p, 4)) != "ArtToolInfo") throw new InvalidDataException("Bad root schema");
        return p;
    }

    private static Member? FieldOrNull(IntPtr type, string name) =>
        Members(type).FirstOrDefault(m => m.Name == name);

    private static string ReadExtendedString(Variant extra, string memberName, out bool memberPresent)
    {
        memberPresent = false;
        if (extra.Type == IntPtr.Zero || extra.Object == IntPtr.Zero) return "";
        var m = Members(extra.Type).FirstOrDefault(x => x.Name == memberName);
        if (m is null) return "";
        memberPresent = true;
        if (m.Kind != 8) return "<non-string>";
        return Str(Marshal.ReadIntPtr(IntPtr.Add(extra.Object, m.Offset)));
    }

    private static Dictionary<string, object?> ScalarFields(IntPtr obj, IntPtr type)
    {
        var result = new Dictionary<string, object?>();
        foreach (var member in Members(type))
        {
            if (member.Kind == 8)
            {
                result[member.Name] = Str(Marshal.ReadIntPtr(IntPtr.Add(obj, member.Offset)));
                continue;
            }
            var values = new List<object>();
            for (int i = 0; i < member.Width; i++)
            {
                IntPtr address = IntPtr.Add(obj, member.Offset + i * member.UnitSize);
                object? value = member.Kind switch
                {
                    10 => Marshal.PtrToStructure<float>(address),
                    11 or 13 => (sbyte)Marshal.ReadByte(address),
                    12 or 14 => Marshal.ReadByte(address),
                    15 or 17 => Marshal.ReadInt16(address),
                    16 or 18 => (ushort)Marshal.ReadInt16(address),
                    19 => Marshal.ReadInt32(address),
                    20 => (uint)Marshal.ReadInt32(address),
                    21 => (float)BitConverter.Int16BitsToHalf(Marshal.ReadInt16(address)),
                    _ => null,
                };
                if (value is null) break;
                values.Add(value);
            }
            if (values.Count == member.Width) result[member.Name] = values;
        }
        return result;
    }

    private static object? ExtendedScalars(Variant extra)
    {
        if (extra.Type == IntPtr.Zero || extra.Object == IntPtr.Zero) return null;
        return new
        {
            schema = Members(extra.Type).Select(m => new { m.Name, m.Kind, m.Width, m.Offset }),
            values = ScalarFields(extra.Object, extra.Type),
        };
    }

    private static object MaterialScalars(IntPtr material, IntPtr materialType, Member? edMember, Member? mapsMember, Member? nameMember)
    {
        object? extended = null;
        if (edMember is not null)
            extended = ExtendedScalars(Marshal.PtrToStructure<Variant>(IntPtr.Add(material, edMember.Offset)));
        var maps = new List<object>();
        if (mapsMember is not null)
        {
            IntPtr value = IntPtr.Add(material, mapsMember.Offset);
            int count = Marshal.ReadInt32(value);
            IntPtr array = Marshal.ReadIntPtr(value, 4);
            IntPtr mapType = mapsMember.RefType;
            int stride = GrannyGetTotalObjectSize(mapType);
            Member? usageMember = FieldOrNull(mapType, "Usage");
            Member? mapRefMember = FieldOrNull(mapType, "Map");
            for (int i = 0; i < count; i++)
            {
                IntPtr entry = IntPtr.Add(array, i * stride);
                string usage = usageMember is null ? "" : Str(Marshal.ReadIntPtr(IntPtr.Add(entry, usageMember.Offset)));
                IntPtr leaf = mapRefMember is null ? IntPtr.Zero : Marshal.ReadIntPtr(IntPtr.Add(entry, mapRefMember.Offset));
                object? leafValues = null, leafExtended = null;
                string leafName = "";
                if (leaf != IntPtr.Zero)
                {
                    if (nameMember is not null) leafName = Str(Marshal.ReadIntPtr(IntPtr.Add(leaf, nameMember.Offset)));
                    leafValues = ScalarFields(leaf, materialType);
                    if (edMember is not null)
                        leafExtended = ExtendedScalars(Marshal.PtrToStructure<Variant>(IntPtr.Add(leaf, edMember.Offset)));
                }
                maps.Add(new { usage, map_name = leafName, values = leafValues, extended_data = leafExtended });
            }
        }
        return new { values = ScalarFields(material, materialType), extended_data = extended, maps };
    }

    private static int Main(string[] args)
    {
        if (IntPtr.Size != 4)
        {
            Console.Error.WriteLine("Run as x86.");
            return 2;
        }
        if (args.Length != 1)
        {
            Console.Error.WriteLine("Usage: granny_material_name_dump_dotnet input.gr2");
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
            var textures = new List<object>();
            for (int i = 0; i < info.TextureCount; i++)
            {
                var texture = Marshal.PtrToStructure<Texture>(PtrAt(info.Textures, i));
                textures.Add(new
                {
                    index = i,
                    from_file_name = Str(texture.FromFileName),
                    width = texture.Width,
                    height = texture.Height,
                    image_count = texture.ImageCount
                });
            }

            IntPtr root = IntPtr.Zero;
            IntPtr materialType = IntPtr.Zero, textureType = IntPtr.Zero;
            Member? mapsMember = null, nameMember = null, textureMember = null, fromFileMember = null, edMember = null;
            try
            {
                root = RootType();
                materialType = FieldOrNull(root, "Materials")?.RefType ?? IntPtr.Zero;
                textureType = FieldOrNull(root, "Textures")?.RefType ?? IntPtr.Zero;
                if (materialType != IntPtr.Zero)
                {
                    mapsMember = FieldOrNull(materialType, "Maps");
                    nameMember = FieldOrNull(materialType, "Name");
                    textureMember = FieldOrNull(materialType, "Texture");
                    edMember = FieldOrNull(materialType, "ExtendedData");
                }
                if (textureType != IntPtr.Zero)
                    fromFileMember = FieldOrNull(textureType, "FromFileName");
            }
            catch (Exception)
            {
                root = IntPtr.Zero;  // 类型树不可用时退回纯结构读出（name/map_count 仍可靠）
            }

            var materials = new List<object>();
            for (int i = 0; i < info.MaterialCount; i++)
            {
                IntPtr matPtr = PtrAt(info.Materials, i);
                var material = Marshal.PtrToStructure<Material>(matPtr);
                string shaderName = "";
                string? esEffectName = null;
                string? extendedError = null;
                var maps = new List<object>();
                try
                {
                    if (materialType != IntPtr.Zero && mapsMember is not null)
                    {
                        // ExtendedData 必须走类型树偏移：真实 granny_material 在 Maps 之后
                        // 还有 Texture 等成员，结构体前缀读到的偏移是错的（struct 布局只在
                        // Name/MapCount/Maps 上与序列化布局巧合一致，ExtendedData 不重合）。
                        Variant extra = default;
                        if (edMember is not null)
                            extra = Marshal.PtrToStructure<Variant>(IntPtr.Add(matPtr, edMember.Offset));
                        shaderName = ReadExtendedString(extra, "Shader Name", out _);
                        string esRaw = ReadExtendedString(extra, "ESEffectName", out bool esPresent);
                        esEffectName = esPresent ? esRaw : null;

                        IntPtr mapsValue = IntPtr.Add(matPtr, mapsMember.Offset);
                        int mapCount = Marshal.ReadInt32(mapsValue);
                        IntPtr mapArray = Marshal.ReadIntPtr(mapsValue, 4);
                        if (mapCount < 0 || mapCount > 64) throw new InvalidDataException($"Maps count {mapCount}");
                        if (mapCount > 0 && mapArray != IntPtr.Zero)
                        {
                            IntPtr mapType = mapsMember.RefType;
                            int stride = GrannyGetTotalObjectSize(mapType);
                            Member? usageMember = FieldOrNull(mapType, "Usage");
                            Member? mapRefMember = FieldOrNull(mapType, "Map");
                            for (int j = 0; j < mapCount; j++)
                            {
                                IntPtr entry = IntPtr.Add(mapArray, j * stride);
                                string usage = usageMember is null ? "" : Str(Marshal.ReadIntPtr(IntPtr.Add(entry, usageMember.Offset)));
                                IntPtr leaf = mapRefMember is null ? IntPtr.Zero : Marshal.ReadIntPtr(IntPtr.Add(entry, mapRefMember.Offset));
                                string leafName = leaf != IntPtr.Zero && nameMember is not null
                                    ? Str(Marshal.ReadIntPtr(IntPtr.Add(leaf, nameMember.Offset))) : "";
                                string texName = "";
                                if (leaf != IntPtr.Zero && textureMember is not null && fromFileMember is not null)
                                {
                                    IntPtr tex = Marshal.ReadIntPtr(IntPtr.Add(leaf, textureMember.Offset));
                                    if (tex != IntPtr.Zero)
                                        texName = Str(Marshal.ReadIntPtr(IntPtr.Add(tex, fromFileMember.Offset)));
                                }
                                maps.Add(new { usage, map_name = leafName, texture = texName });
                            }
                        }
                    }
                }
                catch (Exception ex)
                {
                    extendedError = ex.Message;
                }

                materials.Add(new
                {
                    index = i,
                    name = Str(material.Name),
                    map_count = material.MapCount,
                    shader_name = shaderName,
                    es_effect_name = esEffectName,
                    maps,
                    scalar_graph = materialType != IntPtr.Zero ? MaterialScalars(matPtr, materialType, edMember, mapsMember, nameMember) : null,
                    extended_error = extendedError
                });
            }

            Console.WriteLine(JsonSerializer.Serialize(
                new { source, textures, materials },
                new JsonSerializerOptions { WriteIndented = true }));
            return 0;
        }
        finally
        {
            GrannyFreeFile(file);
        }
    }
}
