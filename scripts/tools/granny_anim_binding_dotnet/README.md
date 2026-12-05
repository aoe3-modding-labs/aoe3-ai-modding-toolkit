# Granny animation binding validator (.NET x86)

Validates how GR2 animation tracks bind to a model skeleton without launching
the game. It can sample the real Granny runtime or explicitly simulate
positional and ordinal-binary-search binding hypotheses.

## External dependencies

- .NET 8 SDK to build; publish self-contained for a machine without the runtime.
- A compatible 32-bit Granny `granny2.dll` beside the executable or on `PATH`.
  The runtime is proprietary and is not included with this source package.

```powershell
dotnet publish .\granny_anim_binding_dotnet.csproj -c Release -r win-x86 --self-contained true
```

## Usage

```powershell
.\bin\Release\net8.0\win-x86\publish\granny_anim_binding_dotnet.exe `
  model.gr2 animation.gr2 --bones root,hand --times 0,0.5,1 --json out.json
```

Modes and checks:

- Default: real runtime binding through `GrannyInstantiateModel`,
  `GrannyPlayControlledAnimation`, `GrannySetModelClock`, and
  `GrannySampleModelAnimations`. The track-group name is patched in memory to
  the skeleton name during binding; input files are not modified.
- `--alias-bind`: also patches transform-track names to matching skeleton bone
  names using space/underscore-insensitive matching. Use only when that alias
  contract has been verified for the input.
- `--binary-search-bind`: simulates ordinal binary-search lookup over the track
  array and reports unsorted input or tracks that would not be found.
- `--index-bind`: simulates positional `track i -> bone i` binding and reports
  whether track and bone counts make that hypothesis possible.
- `--rest-check`: asserts that watched bones keep their rest position and
  orientation at every sampled time. Scale is excluded.
- `--check <animation_contract.json>`: runs the built-in 16-station
  `bone_launchpoint` position and `bone_hole_01` scale-schedule contract. This
  is a specialized compatibility check, not a general animation schema.
- `--dump-orders`: prints skeleton bone order and transform-track order.

Always pass `--bones` and `--times` for general rigs; the defaults belong to the
specialized compatibility check. Exit code 0 means the requested checks passed,
1 denotes an execution failure, 2 denotes usage/tool errors, and 3 denotes a
failed `--check` or `--rest-check` assertion.

## Boundary

The source and its synthetic packaging tests do not require Granny. Real pose
sampling and all runtime-specific claims still require a separately licensed,
compatible Granny runtime and representative input files.
