# 第三方组件与授权说明

本文件记录公开工具直接声明或明确依赖的第三方组件。包管理器会在接收方环境中下载这些组件；本候选包不捆绑它们的 DLL、EXE、NuGet 包、Python wheel、游戏资产或 Havok 资源。

本文件不是本仓库自有代码和文档的许可证。自有代码采用根目录 [MIT 许可证](LICENSE)；`docs/`、`cases/`、`prompts/` 的自有文档、案例与提示词采用 [CC BY 4.0](LICENSE-docs.md)。MIT 与 CC BY 4.0 仅适用于对应的自有内容，不覆盖或替换下列第三方组件、外部软件、游戏资产与 Granny 的各自条款，也不构成这些第三方内容的再分发授权。

## Python 依赖

| 组件 | 用途 | 授权说明 |
|---|---|---|
| NumPy | 数值、矩阵、人物源模检查、GR2 连通块与重定向计算 | BSD-3-Clause，以安装版本发行声明为准 |
| Pillow | PNG 读取、写回与图像检查 | HPND / MIT-CMU，以安装版本发行声明为准 |
| SciPy | 人物网格连通分量分析 | BSD-3-Clause，以安装版本发行声明为准 |
| python-lz4 | AoE3 BAR 中 `alz4` 数据块解压 | BSD-3-Clause；上游为 `python-lz4`，底层 LZ4 另有其许可证 |
| pytest | 仅开发与测试使用 | MIT |

## Blender

`inspect_blend_contract.py`、`inspect_fbx_uv_layers.py`、`normalize_transform.py`、`bake_uv_ao.py`、`quick_obj_preview.py`、`count_blend_polys.py` 与 `gr2_island_atlas.py` 必须在接收方自行安装的 Blender 中运行。本包不分发 Blender、其 Python 运行时、GPU 驱动或任何 Blender 构建产物；Blender 本身按其 GPL 条款分发，使用这些脚本不改变该条款，也不构成对 Blender 的再分发。脚本行为依赖 Blender 版本与图形后端，本包未固定或验证所有版本。

## 未分发的 GR2 导入器

`blender_gr2_importer/` **不在本公开包内**。该上游项目未声明 LICENSE，公开包无法为其选择或转授许可证；它同时依赖外部 `divine.exe`、`rootreader.exe` 与 32 位 `granny2.dll`，这些组件也不随包提供。本包不声明任何对该导入器、Divine、rootreader 或 Granny 运行时的授权。需要时应自行取得上游组件并独立评估其许可证、来源与兼容性。

## .NET DDT 编码器依赖

`ddt_bcn_encoder_dotnet.csproj` 固定以下直接依赖；还原时还可能产生传递依赖，完整闭包以 `dotnet restore` 生成的 `project.assets.json` 为准。

| 组件与版本 | 用途 | 授权说明 |
|---|---|---|
| BCnEncoder.Net 2.2.1 | BC1/BC3 编码与解码 | NuGet 元数据声明 `MIT OR Unlicense` |
| SixLabors.ImageSharp 3.1.5 | PNG 读取、写出和 mip 缩放 | **Six Labors Split License 1.0**，不是无条件 Apache-2.0；满足其开源/源码可用、传递依赖、收入或非营利条件时适用 Apache-2.0，否则需按 Six Labors 商业条款评估 |
| CommunityToolkit.HighPerformance 8.4.0 | BCnEncoder.Net 的传递依赖 | MIT |

ImageSharp 3.1.5 的包内许可证为 `Six Labors Split License Version 1.0, June 2022`。公开使用者必须根据自己的组织性质、收入、使用方式和分发方式确认适用条款，不能只凭“可从 NuGet 下载”推定可自由商用。

## .NET Granny 源码工具

`granny_*_dotnet/` 与 `gr2_*_dotnet/` 下的契约、网格、材质、顶点、动画、OBJ、权重、动画绑定、网格嫁接、顶点位置、UV、单位制、比例、骨骼名写回、动画拆合与动画缩放工具以 .NET 8 / `win-x86` 源码形式提供，不声明额外 NuGet `PackageReference`。接收方需自行安装 .NET 8 SDK 构建；本包不包含构建生成的 DLL、EXE、PDB、`bin/`、`obj/` 或 `publish/`。

这些工具通过 P/Invoke 调用专有 Granny 运行时。**Granny 仅提供调用源码，不提供运行时或导出器**；接收方必须合法自备与目标 GR2 和工具兼容的 32 位 `granny2.dll`，放在可执行文件同目录或 `PATH`，并按各项目说明选择构建时复制属性。`GrannyDllPath`、`GrannyRuntimePath`、`AOE3_GRANNY2_DLL`、`GRANNY_CONTRACT_DUMP`、`GRANNY_ANIM_DUMP`、`GRANNY_ANIM_BIND` 与 `GRANNY_WEIGHT_DUMP` 是不同用途的配置，详见[工具与依赖](docs/TOOLING_ZH.md)。

## 格式参考与外部软件

- `havok_tagfile.py` 的文档记录 HKLib（MIT）等格式参考来源；本包不捆绑 Havok SDK、Havok 运行时或任何官方 HKT。
- Blender、3ds Max、Granny、AoE3 DE、AoMR 以及游戏官方资源均由接收方另行合法获取，不因本工具包而获得授权。
- 本包不包含 `granny2.dll`、3ds Max Granny Exporter、游戏解包资产或任何编译后的 Granny 工具。纯 Python GR2 读取器与 P/Invoke 源码工具都不能被理解为替代完整 Granny SDK，或已经验证全部 GR2 变体。
- 公开合成测试、无 DLL 源码构建和假运行时复制测试不构成真实 Granny 读写、动画采样或游戏内兼容性的证明；这些验证需要接收方另行使用合规运行时、代表性输入和游戏环境完成。
