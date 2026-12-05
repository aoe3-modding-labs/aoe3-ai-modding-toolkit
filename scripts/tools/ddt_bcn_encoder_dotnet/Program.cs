// ddt_bcn_encoder: encode a PNG into an AoE3 DE RTS3 DDT using BCnEncoder,
// with explicit container metadata and block-compressed BC1/BC3 output.
//
// Container layout (little-endian):
//   "RTS3" magic, 4 param bytes (usage, colorspace, format, mip count),
//   u32 width, u32 height, then `mips` × (u32 offset, u32 length) table,
//   then raw BC blocks per mip level.
//
// Format byte values observed in official assets:
//   4 = BC1 (DXT1, 0.5 bpp)   — normals/masks in official content
//   9 = BC3 (DXT5, 1.0 bpp)   — alpha-carrying quality basecolor in the
//       verified RTS3 dialect; format byte 9 does not imply a BC7 payload.
//   8 = BC3 (DXT5, 1.0 bpp)   — alpha-carrying variants
//
// Usage:
//   ddt_bcn_encoder <input.png> --format bc1|bc3 --params b0,b1,b2
//                   --mips N --output <out.ddt>

using System.Buffers.Binary;
using BCnEncoder.Decoder;
using BCnEncoder.Encoder;
using BCnEncoder.Shared;
using SixLabors.ImageSharp;
using SixLabors.ImageSharp.PixelFormats;
using SixLabors.ImageSharp.Processing;

static int Fail(string message)
{
    Console.Error.WriteLine(message);
    return 1;
}

if (args.Length < 1)
{
    return Fail("usage: ddt_bcn_encoder <in.png> --format bc1|bc3 --params b0,b1,b2 --mips N --output out.ddt\n" +
                "       ddt_bcn_encoder --decode <in.ddt> --output out.png [--level N]");
}

if (args[0] == "--decode")
{
    string? decodeInput = null;
    string? decodeOutput = null;
    var decodeLevel = 0;
    for (var i = 1; i < args.Length; i++)
    {
        switch (args[i])
        {
            case "--output": decodeOutput = args[++i]; break;
            case "--level": decodeLevel = int.Parse(args[++i]); break;
            default:
                if (decodeInput is null) { decodeInput = args[i]; break; }
                return Fail($"unknown arg: {args[i]}");
        }
    }
    if (decodeInput is null || decodeOutput is null)
    {
        return Fail("--decode needs input ddt and --output png");
    }

    var bytes = File.ReadAllBytes(decodeInput);
    if (bytes.Length < 16 || bytes[0] != (byte)'R' || bytes[1] != (byte)'T')
    {
        return Fail("not an RTS3 ddt");
    }
    var ddtMips = bytes[7];
    var ddtWidth = BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(8));
    var ddtHeight = BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(12));
    var formatByte = bytes[6];
    var decodeFormat = formatByte switch
    {
        4 => CompressionFormat.Bc1,
        8 => CompressionFormat.Bc3,
        9 => CompressionFormat.Bc3,  // RTS3 dialect: 9 carries BC3 payloads (see header comment)
        _ => (CompressionFormat)(-1),
    };
    if ((int)decodeFormat == -1)
    {
        return Fail($"unknown format byte {formatByte}");
    }
    var mipOffset = BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(16 + decodeLevel * 8));
    var mipLength = BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(20 + decodeLevel * 8));
    var data = bytes.AsSpan((int)mipOffset, (int)mipLength);
    var levelWidth = (int)(ddtWidth >> decodeLevel);
    var levelHeight = (int)(ddtHeight >> decodeLevel);

    var decoder = new BcDecoder();
    var colors = decoder.DecodeRaw(data.ToArray(), levelWidth, levelHeight, decodeFormat);
    var rgba = new byte[colors.Length * 4];
    for (var i = 0; i < colors.Length; i++)
    {
        rgba[i * 4 + 0] = colors[i].r;
        rgba[i * 4 + 1] = colors[i].g;
        rgba[i * 4 + 2] = colors[i].b;
        rgba[i * 4 + 3] = colors[i].a;
    }
    using var decoded = Image.LoadPixelData<Rgba32>(rgba, levelWidth, levelHeight);
    decoded.SaveAsPng(decodeOutput);
    Console.WriteLine($"decoded {decodeInput} format={decodeFormat} level={decodeLevel} {levelWidth}x{levelHeight} -> {decodeOutput}");
    return 0;
}

var input = args[0];
string? output = null;
var format = "bc3"; // Verified default: BC3 payload with RTS3 format byte 9.
byte p0 = 0, p1 = 4, p2 = 9;
var mips = 0; // 0 = auto (full chain down to 4x4)

for (var i = 1; i < args.Length; i++)
{
    switch (args[i])
    {
        case "--format": format = args[++i].ToLowerInvariant(); break;
        case "--params":
            var parts = args[++i].Split(',');
            p0 = byte.Parse(parts[0]); p1 = byte.Parse(parts[1]); p2 = byte.Parse(parts[2]);
            break;
        case "--mips": mips = int.Parse(args[++i]); break;
        case "--renormalize": break;
        case "--output": output = args[++i]; break;
        default: return Fail($"unknown arg: {args[i]}");
    }
}

var compression = format switch
{
    "bc1" or "dxt1" => CompressionFormat.Bc1,
    "bc3" or "dxt5" => CompressionFormat.Bc3,
    "bc7" => CompressionFormat.Bc7,
    _ => (CompressionFormat)(-1),
};
if ((int)compression == -1)
{
    return Fail($"unknown format: {format}");
}
if (output is null)
{
    return Fail("--output required");
}

var renormalize = args.Contains("--renormalize");

using var image = Image.Load<Rgba32>(input);
var width = image.Width;
var height = image.Height;
if (width % 4 != 0 || height % 4 != 0)
{
    return Fail($"size must be multiple of 4, got {width}x{height}");
}
if (mips <= 0)
{
    mips = 1;
    var longest = Math.Max(width, height);
    while (longest > 4) { longest >>= 1; mips++; }
}

var encoder = new BcEncoder(compression)
{
    OutputOptions =
    {
        GenerateMipMaps = false,
        Quality = CompressionQuality.BestQuality,
        Format = compression,
    },
};

var mipData = new List<byte[]>();
using (var level = image.Clone())
{
    for (var m = 0; m < mips; m++)
    {
        // Non-square atlases (e.g. 2048x1024) must halve BOTH axes per level;
        // the old side*side path square-encoded them and produced 2x payloads.
        var lw = Math.Max(4, width >> m);
        var lh = Math.Max(4, height >> m);
        if (m > 0)
        {
            level.Mutate(x => x.Resize(lw, lh, KnownResamplers.Lanczos3));
        }
        var pixels = new byte[lw * lh * 4];
        level.CopyPixelDataTo(pixels);
        if (renormalize && m > 0)
        {
            // Normal maps: downscaling averages tangent-space vectors toward
            // flat.  Restore unit length so relief survives the mip chain.
            for (var p = 0; p < pixels.Length; p += 4)
            {
                var x = pixels[p] / 127.5f - 1f;
                var y = pixels[p + 1] / 127.5f - 1f;
                var z = pixels[p + 2] / 127.5f - 1f;
                var len = MathF.Sqrt(x * x + y * y + z * z);
                if (len < 1e-5f) { continue; }
                pixels[p] = (byte)Math.Clamp((int)((x / len * 0.5f + 0.5f) * 255f), 0, 255);
                pixels[p + 1] = (byte)Math.Clamp((int)((y / len * 0.5f + 0.5f) * 255f), 0, 255);
                pixels[p + 2] = (byte)Math.Clamp((int)((z / len * 0.5f + 0.5f) * 255f), 0, 255);
            }
        }
        mipData.Add(encoder.EncodeToRawBytes(pixels, lw, lh, BCnEncoder.Encoder.PixelFormat.Rgba32)[0]);
    }
}

var headerSize = 16 + mips * 8;
using var stream = new MemoryStream();
var header = new byte[headerSize];
"RTS3"u8.CopyTo(header);
header[4] = p0; header[5] = p1; header[6] = p2; header[7] = (byte)mips;
BinaryPrimitives.WriteUInt32LittleEndian(header.AsSpan(8), (uint)width);
BinaryPrimitives.WriteUInt32LittleEndian(header.AsSpan(12), (uint)height);
var offset = headerSize;
for (var m = 0; m < mips; m++)
{
    BinaryPrimitives.WriteUInt32LittleEndian(header.AsSpan(16 + m * 8), (uint)offset);
    BinaryPrimitives.WriteUInt32LittleEndian(header.AsSpan(20 + m * 8), (uint)mipData[m].Length);
    offset += mipData[m].Length;
}
stream.Write(header);
foreach (var data in mipData)
{
    stream.Write(data);
}
File.WriteAllBytes(output, stream.ToArray());

Console.WriteLine($"wrote {output} format={format} params=({p0},{p1},{p2},{mips}) {width}x{height} {stream.Length} bytes");
return 0;
