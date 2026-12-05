# Granny animation dump (.NET x86)

This tool uses the installed .NET 8 SDK to produce a self-contained x86
executable and calls the official Granny 2.11.8 `granny2.dll` through P/Invoke.
The proprietary DLL is not included; provide a legally obtained 32-bit copy.

The source projects build without the DLL. To copy it into the build and publish
directories, pass its full path as the optional `GrannyDllPath` MSBuild property.
Alternatively, copy it beside the executable before running it. When
`dotnet_tool.py` publishes a missing tool, it forwards `AOE3_GRANNY2_DLL` as
`GrannyDllPath`.

Example:

```powershell
dotnet publish .\granny_anim_dump_dotnet.csproj -c Release -r win-x86 --self-contained true -p:GrannyDllPath="<FULL_PATH_TO_GRANNY2_DLL>"
.\bin\Release\net8.0\win-x86\publish\granny_anim_dump_dotnet.exe --output dump.txt file1.gr2 file2.gr2
```
