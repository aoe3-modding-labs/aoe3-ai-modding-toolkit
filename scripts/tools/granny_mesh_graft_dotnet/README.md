# Granny mesh graft tool (.NET x86)

Rewrites GR2 through the compatible Granny data-tree writer. The host/template
keeps its file, skeleton, model, material, and selected binding objects while
geometry is grafted from a donor. This is a controlled repair/interchange tool,
not a replacement for the normal FBX to Granny export pipeline.

## External dependencies and build

- .NET 8 SDK and a 32-bit process (`win-x86`).
- A compatible Granny `granny2.dll` beside the executable or on `PATH`.
  The proprietary runtime is not included with this source package.

```powershell
dotnet publish .\granny_mesh_graft_dotnet.csproj -c Release -r win-x86 --self-contained true
```

To copy an explicitly supplied runtime into the build output, pass
`-p:GrannyRuntimePath=<path-to-granny2.dll>` to `dotnet publish`. Without that
property the project has no runtime-file dependency.

All output paths must name new files; existing outputs are refused. Validate
written files independently before deployment.

## Name-matched rigid mode

```powershell
granny_mesh_graft_dotnet.exe template.gr2 donor.gr2 output.gr2
```

Template and donor must have the same mesh inventory and matching mesh names.
Each matched mesh must have exactly one bone binding with the same bone name.
Only matching geometry and conservative binding bounds are grafted; the
host/template binding name and SDK-owned triangle metadata remain authoritative.

## Explicit skinned mode

```powershell
granny_mesh_graft_dotnet.exe template.gr2 donor.gr2 output.gr2 `
  --skinned donor_mesh_a:0,donor_mesh_b:1 [--skeleton]
```

The map must cover every template mesh by index. Multi-bone binding arrays move
with their donor geometry, preserving mesh-local weight-index semantics. Every
donor binding bone must exist in the template skeleton. `--skeleton` additionally
copies matching donor bone transforms and inverse-world matrices after checking
skeleton and bone counts.

## Single-mesh mode

```powershell
granny_mesh_graft_dotnet.exe host.gr2 donor.gr2 output.gr2 `
  --single HOST_MESH DONOR_MESH [x,y,z donor_positions.bin] [--scale factor] [--rot r00,...,r22]
```

Replaces one named host mesh with a one-mesh donor while keeping the other host
meshes and host material binding. The donor must have exactly one material
binding, and all donor bones must exist in the host skeleton.

`donor_positions.bin` contains float32 XYZ triples, for example from
`gr2_obj_io.py --verts-bin`. Supplying it lets the tool locate the position
buffer by matching values rather than guessing a stride. The optional transform
uses row-major, row-vector rotation (`p' = p * R`), then scale and translation.
Written geometry, binding names, mesh counts, and transformed direction bytes
are read back where applicable before success is reported.

## Boundary

The source package contains no Granny runtime, compiled executable, or game
asset. Synthetic public tests audit source closure only; real GR2 grafting and
readback require the external runtime and separately validated inputs.
