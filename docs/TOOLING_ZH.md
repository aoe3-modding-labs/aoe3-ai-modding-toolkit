# 工具、依赖与分发边界

本文列出当前公开包已收编的可执行工具、运行依赖、合成测试和格式边界。工具只证明其明确覆盖的读取、编码或检查能力，不把静态 `PASS` 当成游戏内验收。

---

## 1. 当前工具总览

| 分组 | 工具 | 作用与边界 |
|---|---|---|
| 人物准入 | `tripo_character_intake_gate.py` | Tripo/AI 人物 GLB 量化检查，可选 Blender 八视角审图；不替代用户 GO |
| 人物准入辅助 | `_tripo_intake_render_blender.py` | 由门禁调用的 Blender 后台渲染器，不是独立生产入口 |
| DDT | `ddt_bcn_encoder_dotnet/` | .NET 8 源码；PNG 与 BC1/BC3 RTS3 DDT 双向转换，不含编译产物 |
| DDT | `ddt_predeploy_gate.py` | BC1/BC3 容器、 mip、尺寸、alpha、白色预算、噪点和契约检查 |
| DDT | `read_ddt.py` | **仅 DXT1/BC1** 的 RTS3 DDT 回读为 PNG；不要用于 BC3 |
| GR2 | `gr2_reader.py` | 纯 Python 容器、类型树、骨架与动画轨道读取 |
| GR2 | `gr2_bounds.py` | 从顶点 Position 计算模型空间包围盒 |
| GR2 | `gr2_tricount.py` | 从 TriTopology 和顶点数组统计三角面与顶点 |
| GR2 OBJ | `gr2_obj_io.py` | 解析/拆分 `granny_obj_dump_dotnet` 的 OBJ dump，导出 float32 顶点缓冲；严格校验全局连续索引 |
| GR2 连通块 | `gr2_part_edit.py` | 网格连通分量 census、按种子扩展、岛屿 OBJ 与 `gr2_vertex_patch` 参数生成 |
| GR2 审阅 | `gr2_island_atlas.py` | Blender 为每个岛屿渲染标注图与包围盒表，供人工按 id 审查 |
| GR2 写回 | `gr2_vertex_patch_dotnet/`、`gr2_units_rescale_dotnet/`、`gr2_scale_dotnet/` | .NET 8 源码；写回顶点位置/骨骼/OBB、单位制或任意比例；须外部 32 位 Granny DLL |
| GR2 写回 | `gr2_uv_patch_dotnet/`（实验性）、`gr2_bone_rename_dotnet/` | UV 子集/全量写回；skeleton/bone/model 改名；均不改拓扑或权重 |
| GR2 动画 | `granny_anim_split_dotnet/`、`granny_anim_merge_dotnet/`、`gr2_anim_scale_dotnet/` | 死亡 GR2 拆合、指定骨骼位置曲线缩放；须外部 DLL |
| Blender 基础 | `inspect_blend_contract.py`、`inspect_fbx_uv_layers.py`、`count_blend_polys.py` | 只读报告 `.blend`/FBX 的几何、材质、UV、骨架、权重和面数 |
| Blender 基础 | `normalize_transform.py`、`bake_uv_ao.py`、`quick_obj_preview.py` | 变换烘焙与最低点归零、Cycles AO 烘焙、OBJ 多视角预览 |
| 人物重定向 | `aoe3_retarget_mixamo.py` | 官方 Bip01 动作 → Mixamo 命名 `prepared_rig` 契约 |
| 人物附件 | `aoe3_attachment_bone.py` | 在 `prepared_rig` 上增加旋转/位置来自不同骨骼的辅助骨 |
| GR2 门禁 | `gr2_predeploy_gate.py` | 完整预部署契约：通用几何/骨架/动画/材质/物理检查，以及同槽参照、蒙皮语义和动画姿势检查 |
| 契约批跑 | `run_gate_contracts.py` | 批量分派 GR2/DDT 契约，逐份输出报告并聚合通过状态 |
| Granny 源码 | `granny_contract_dump_dotnet/` 等 7 个读取项目 + `dotnet_tool.py` | .NET 8 x86 P/Invoke 源码；读取契约、骨架、网格、材质、顶点、动画和 OBJ，不含 DLL/EXE |
| 人物 Granny | `granny_mesh_graft_dotnet/`、`granny_weight_dump_dotnet/`、`granny_anim_binding_dotnet/` | 网格嫁接、逐顶点权重 dump/重映射、真实运行时或模拟动画绑定；均须外部兼容 32 位 Granny DLL |
| 人物语义 | `skin_semantics_compare.py` | 通过各网格自己的绑定表按骨名比较逐顶点 `(骨名, 权重)` 多重集，不直接比较数字索引 |
| 部署 | `deploy_live.py` | 默认 dry-run、显式 apply、门禁、精确文件备份、SHA-256 回读与受限回滚 |
| 建筑供体 | `donor_audit.py` + `building_route_templates/` | 建模前审计官方宿主，提供主状态/建造/损坏/死亡契约模板 |
| XML / BAR | `animfile_predeploy_gate.py` | animfile、material 与普通 XML 的良构、引用、组件、附件和 CRLF 检查 |
| XML / BAR | `game_bar_files.py` + `bar_archive.py` | 官方 ESPN BAR 索引、指定资源提取与 `alz4` 解压 |
| Havok | `havok_tagfile.py` | Havok 2018 tagfile 元数据解析和命令行自检 |
| DCC | `run_dcc_queued.ps1` | Windows PowerShell 下 Blender/3ds Max 任务互斥排队、日志与完成记录 |

纯 Python 的 `gr2_reader.py` 系列只支持官方 `b867b0ca` 系列布局，**不支持 3ds Max/Granny 压缩的 `29de6cc0` 输出**。Blender 基础脚本和 `gr2_obj_io.py` 只处理 `.blend`、FBX 或 Granny OBJ dump，不解析 GR2 容器。GR2 写回工具依赖外部 Granny 运行时，且真实写回未在公开包内验证。需要完整 GR2 支持时，仍须使用接收方自行准备的合法 Granny 工具链；本包不包含 `granny2.dll`。

---

## 2. 安装与完整合成测试

要求 Python 3.10+。PowerShell 示例：

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest scripts/tools/tests -q
```

Python 运行依赖：NumPy、Pillow、SciPy、python-lz4；pytest 仅用于测试。当前实测基线为 Python 3.12、NumPy 2.x、Pillow 12.x、SciPy 1.x、python-lz4 4.x 和 pytest 9.x。

公开测试在临时目录合成 GLB、PNG、DDT、GR2 占位文件、OBJ dump、prepared rig NPZ、CSV、BAR、HKT、XML、部署文件或 DCC 作业，不读取游戏解包资产。P0 的 GR2 门禁、供体审计和蒙皮语义测试会替换为假 dump 工具；mesh graft、weight dump 和 anim binding 的公开测试只审核源码闭包与隐私边界，**没有执行真实 GR2 嫁接、权重读写或动画采样**。新增的 GR2 写回项目测试覆盖源码闭包、无 DLL 构建、假 DLL 复制、参数/输入契约和纯函数校验，**没有执行真实数据树写回**；Mixamo 重定向测试使用假可执行文件模拟三个 Granny 工具的 JSON 输出，只证明 Python 编排与矩阵数学。部署测试只在临时 `mods` 沙箱验证 dry-run/apply/rollback，不接触真实游戏 mod。

额外运行时规则：

- 有 .NET SDK 时，测试会从导出的 `.csproj` 和 `Program.cs` 在临时目录构建并执行 BC1、BC3 往返；缺少 .NET SDK 时该项显示 `skipped`。
- Granny 读取项目可在无 `granny2.dll` 时构建；测试也用纯文本假 DLL 验证构建时复制，但不会加载它。只有显式设置 `RUN_GRANNY_INTEGRATION=1` 和 `AOE3_GRANNY2_DLL` 才启用一个真实 DLL 加载探针，且该探针只要求真实 DLL 拒绝合成空输入，**仍不覆盖真实 GR2 解析**。
- 新增的 GR2 写回项目同样可在无 DLL 时构建；测试只验证源码闭包、假 DLL 复制和参数契约，不加载真实运行库。
- Blender 基础测试要求 Blender 4.0+，按 `BLENDER_BIN`、`BLENDER`、`PATH`、标准安装目录的顺序查找；岛屿审阅与导入器冒烟要求 Blender 5，按 `BLENDER_EXE`、`PATH` 查找。找不到 Blender 或无头图形后端时显示 `skipped`。
- Windows PowerShell 可用且没有真实 Blender/3ds Max 进程时，DCC 测试会运行一个合成子进程；不满足条件时显示 `skipped`。
- `skipped` 表示对应外部运行时、可选组件或私有清单未就绪，不能写成已通过。构建测试使用临时副本，不在公开源码树留下 `bin/`、`obj/` 或缓存。任何自动测试结果都不能替代真实资产回读和[游戏内验收](ACCEPTANCE_CHECKLIST_ZH.md)。

---

## 3. Tripo/AI 人物源模门禁

```powershell
# 纯 Python 初筛
python scripts/tools/tripo_character_intake_gate.py path\to\source.glb --no-render

# 完整门禁：查找本机 Blender，输出报告与八视角 intake_sheet.jpg
python scripts/tools/tripo_character_intake_gate.py path\to\source.glb --out-dir artifacts\intake_gate\review
```

Blender 查找顺序：`--blender` 参数、`BLENDER_EXE` 环境变量、标准安装目录、`PATH`。退出码为 `0=PASS`、`2=WARN_REVIEW`、`1=FAIL_REGENERATE`。自动结果之后仍须按[准入门禁](INTAKE_GATE_ZH.md)进行缺陷优先人工审查并取得用户 GO。

合成测试不启动所有 Blender 版本，也不覆盖全部显卡和渲染后端。首次正式使用渲染功能时，先用任意合规 GLB 做一次本机冒烟检查。

---

## 4. DDT 编码、回读与内容门禁

### 4.1 从源码构建编码器

需要 .NET 8 SDK，并由 NuGet 还原 BCnEncoder.Net 与 ImageSharp：

```powershell
dotnet build scripts/tools/ddt_bcn_encoder_dotnet/ddt_bcn_encoder_dotnet.csproj -c Release
```

本包只导出源码，不导出 `bin/`、`obj/`、DLL 或 EXE。第三方许可证尤其是 ImageSharp 的 Split License，见[第三方组件说明](../THIRD_PARTY_NOTICES.md)。

### 4.2 编码与解码

```powershell
# BC3：文件头第三参数字节为 9
dotnet run --project scripts/tools/ddt_bcn_encoder_dotnet/ddt_bcn_encoder_dotnet.csproj -c Release -- input.png --format bc3 --params 0,0,9 --mips 1 --output artifacts\texture.ddt

# BC1：文件头第三参数字节为 4
dotnet run --project scripts/tools/ddt_bcn_encoder_dotnet/ddt_bcn_encoder_dotnet.csproj -c Release -- input.png --format bc1 --params 0,0,4 --mips 1 --output artifacts\texture_bc1.ddt

# 用同一编码器回读 BC1/BC3
dotnet run --project scripts/tools/ddt_bcn_encoder_dotnet/ddt_bcn_encoder_dotnet.csproj -c Release -- --decode artifacts\texture.ddt --output artifacts\readback.png --level 0
```

`--params` 是三个文件头字节，第三字节必须与真实负载编码匹配：BC1 常用 `4/5`，BC3 常用 `8/9`。默认格式为 BC3。源码保留显式 BC7 路径，但**本公开包没有验证 BC7 的游戏兼容性或往返结果，不应把 BC7 当作已支持路线**。

### 4.3 纯 Python 回读与门禁

```powershell
# 仅 DXT1/BC1
python scripts/tools/read_ddt.py input_bc1.ddt artifacts\readback.png --level 0

# BC1/BC3 内容与契约门禁
python scripts/tools/ddt_predeploy_gate.py candidate.ddt --contract contract.json --report artifacts\ddt_report.json
```

门禁契约可声明 `params_expected`、`size_expected`、`mips_expected`、`content`、`alpha_policy`、`reference` 等。未声明 reference 时会跳过对应模板检查并记录 `KNOWN_UNKNOWN`，这不等于该纹理已经通过游戏验收。

---

## 5. 官方 GR2 只读检查

```powershell
python scripts/tools/gr2_reader.py input.gr2 --bones
python scripts/tools/gr2_reader.py input.gr2 --meshes
python scripts/tools/gr2_bounds.py input.gr2
python scripts/tools/gr2_tricount.py input.gr2
```

这些工具用于官方 `b867b0ca` 文件的只读内省。包围盒不包含动画后的世界空间蒙皮结果；三角面计数来自序列化索引，不是 Blender 场景估算。遇到不支持或损坏的容器时，应换用合法 Granny SDK 工具，不能把异常输出当作有效测量。

---

## 6. Blender 基础脚本

这些脚本必须在 Blender 内运行，不是普通 Python 脚本；本包不分发 Blender。统一使用 `--python-exit-code 1`，失败时打印一行 JSON 错误并以非零退出。检查/烘焙脚本不修改源 `.blend`；需要写文件的脚本由调用方给出输出路径，`count_blend_polys.py` 只打印统计，`normalize_transform.py` 也不保存文件。

```powershell
# 只读检查 .blend：对象层级、网格/三角面、材质、UV、顶点组、骨架与矩阵
blender -b --python-exit-code 1 --python scripts/tools/inspect_blend_contract.py -- --input scene.blend --output artifacts\inspect\scene.json

# 导入 FBX 后报告每网格的 UV 层与材质
blender -b --python-exit-code 1 --python scripts/tools/inspect_fbx_uv_layers.py -- --input model.fbx --output artifacts\inspect\fbx_uv.json

# 烘焙旋转/缩放并把最低顶点抬到 Z=0；可重复 --object
blender -b --python-exit-code 1 --python scripts/tools/normalize_transform.py -- --input scene.blend --object MeshName --output artifacts\inspect\normalize.json

# 用 Cycles 烘焙 AO；--uv-layer 缺省用活动 UV
blender -b --python-exit-code 1 --python scripts/tools/bake_uv_ao.py -- --blend scene.blend --object-name MeshName --output artifacts\ao.png --size 2048 --samples 96 --margin 12

# Workbench 多视角预览，输出 <out-stem>_<view>.png
blender -b --python-exit-code 1 --python scripts/tools/quick_obj_preview.py -- --obj model.obj --out artifacts\preview.png --views x+,y-,z+,persp --res 800

# 统计当前场景网格；默认文本，-- --json 输出一行 JSON
blender -b model.blend --python-exit-code 1 --python scripts/tools/count_blend_polys.py -- --json
```

边界：

- `inspect_blend_contract.py` 报告基础网格与修改器求值后的三角数、局部包围盒、材质槽、UV 层、颜色属性、顶点组权重统计、骨架骨骼矩阵与几何/蒙皮哈希；它不判断游戏预算，也不解释材质语义。
- `normalize_transform.py` 不重置 location、不改 UV/材质、不保存 `.blend`；需要保存时由调用方在 Blender 内显式保存。
- `bake_uv_ao.py` 只产出 AO PNG，不生成 PBR 贴图组，也不验证 DDT 编码或游戏内光照。Cycles 可用性、采样和显卡后端由本机 Blender 决定。
- `quick_obj_preview.py` 的默认视角针对 Granny OBJ dump 的轴约定调过；其他 OBJ 约定应显式传 `--views`。预览图只用于方向/几何检查，不是美术验收。
- `count_blend_polys.py` 统计已打开场景的对象，不评估修改器；预算请以最终 GR2 的真实顶点/索引为准。

---

## 7. GR2 OBJ dump、连通块与岛屿审阅

### 7.1 `gr2_obj_io.py`

输入契约是 `granny_obj_dump_dotnet` 输出：每个网格一个 `g <name>` 块（可同时有同名 `o`），块内 `v`、`vn`、`vt`、`f`，索引为**全局 1-based 且按网格连续**。负数、0、非三角面、越界索引、缺失 `vt`/`vn` 块或重复组名都会硬失败，不做猜测。

```powershell
# 每个网格写一个独立 OBJ（局部索引归零）
python scripts/tools/gr2_obj_io.py --split dump.obj --out-prefix artifacts\parts\part

# 取指定组的位置，写小端 float32 xyz
python scripts/tools/gr2_obj_io.py --verts-bin dump.obj --group meshShape --out artifacts\parts\verts.bin
```

### 7.2 `gr2_part_edit.py`

子命令按“普查 → 扩集 → 参数”工作。`census` 的 `--min-faces` 统计的是**三角面**，薄封盖可能只有 1–2 个面；`grow` 按顶点重合吸收组件，不使用包围盒包含；`params` 生成 `params.json`、`patched_positions.bin` 和 `official_positions.bin` 供 `gr2_vertex_patch_dotnet` 使用，不改拓扑、权重、UV 或法线。

```powershell
python scripts/tools/gr2_part_edit.py census --obj dump.obj --group meshShape --out-prefix artifacts\parts\gun --min-faces 1
python scripts/tools/gr2_part_edit.py grow --prefix artifacts\parts\gun --seeds 15,16 --epsilon 0.005 --out artifacts\parts\grow.json
python scripts/tools/gr2_part_edit.py emit-obj --prefix artifacts\parts\gun --out-obj artifacts\parts\islands.obj --min-faces 4
python scripts/tools/gr2_part_edit.py params --prefix artifacts\parts\gun --mesh meshShape --grow-file artifacts\parts\grow.json --collapse --out-dir artifacts\parts\patch
```

组件 id 只在网格逐字节相同的情况下跨模型稳定；换模型必须重新 `census`，不能沿用旧 id。

### 7.3 `gr2_island_atlas.py`

```powershell
blender -b --python-exit-code 1 --python scripts/tools/gr2_island_atlas.py -- --island-obj islands.obj --context-obj full.obj --out-dir artifacts\islands --min-faces 12 --views 2
```

每个岛屿写 `islNN_v0.png`（单体）与 `islNN_v1.png`（单体实色 + 全模型线框），`_table.txt` 记录 id 与包围盒。需要 Blender 5 和可用的无头图形后端；渲染失败时脚本报错，不生成空图。它只服务人工审阅，不能作为几何或游戏验收。

---

## 8. GR2 写回工具源码

以下项目都是 .NET 8 / `win-x86` 源码，通过 P/Invoke 调用外部 Granny 运行时；本包不含 DLL、EXE、`bin/`、`obj/` 或 `publish/`。真实写回、回读和游戏内表现均未在公开包内验证。

共同前提：

- 必须以 32 位进程运行；64 位会被拒绝。`gr2_scale_dotnet` 在非 32 位时返回 `1`，本组其余写回工具返回 `2`；判断失败原因时不要依赖统一退出码。
- 必须自行准备合法兼容的 32 位 `granny2.dll`，放在 exe 同目录或 `PATH`。
- 输出文件通常必须不存在；覆盖会被拒绝。
- `GrannyDllPath` 只是可选的构建期复制属性，不验证版本，也不代替运行时冒烟。

```powershell
dotnet publish scripts/tools/gr2_vertex_patch_dotnet/gr2_vertex_patch_dotnet.csproj -c Release -r win-x86 --self-contained true -p:GrannyDllPath="<FULL_PATH_TO_GRANNY2_DLL>"
```

其余项目替换项目名即可。各工具契约：

| 工具 | 命令 | 边界 |
|---|---|---|
| `gr2_vertex_patch_dotnet` | `gr2_vertex_patch_dotnet <template.gr2> <params.json> <patched_positions.bin> <official_positions.bin> <out.gr2>` | 改顶点位置、`bone_edits` 局部位置/朝向、逆世界矩阵和绑定 OBB；不碰拓扑/权重/UV/法线 |
| `gr2_units_rescale_dotnet` | `gr2_units_rescale_dotnet <in.gr2> <params.json> <out.gr2>` | 按 `scale`/`units_per_meter` 缩放位置、骨骼平移、逆世界平移与 OBB，可选 art-tool/初始放置元数据、纹理重定向和逆世界左乘；仅接受单 skeleton、单 model、至少一个 mesh 的纯模型文件，遇到动画或 track 数据直接拒绝 |
| `gr2_scale_dotnet` | `gr2_scale_dotnet <in.gr2> <out.gr2> <gr2tag-int> <sx> <sy> <sz> [dy]` | 按轴缩放**骨骼**：根骨 `LocalTransform.ScaleShear` 乘缩放、可选 `dy` 平移，并为所有骨骼重算 `InverseWorld4x4`；**不改 mesh 顶点**。tag 由调用方给出并回读 |
| `gr2_uv_patch_dotnet` | `gr2_uv_patch_dotnet <official.gr2> <params.json> <official_positions.bin> <official_uv.bin> <output.gr2>` | **实验性**：只改 `TextureCoordinates0`，可全量或子集；本包没有 `official_uv.bin` 与 `uv_writes` 生产者，不能端到端直接运行；**真实 Granny 写回、回读和游戏内表现未在公开包内验证** |
| `gr2_bone_rename_dotnet` | `gr2_bone_rename_dotnet <in.gr2> <out.gr2> [--map old=new,...] [--preset pikeman\|bip01space] [--tag N] [--probe]` | 只改 skeleton/bone/model 名；**不改动画轨道名**，带动画文件应先拆分或另行修轨道，输出为未压缩 `7AF2125C` |
| `granny_anim_split_dotnet` | `granny_anim_split_dotnet <death.gr2> <out_animonly.gr2> <out_modelonly.gr2>` | 把自包含死亡 GR2 拆成动画-only 与模型-only 两件 |
| `granny_anim_merge_dotnet` | `granny_anim_merge_dotnet <model.gr2> <anim.gr2> <output.gr2>` | 把动画负载并入模型，生成自包含死亡 GR2；输出必须尚不存在 |
| `gr2_anim_scale_dotnet` | `gr2_anim_scale_dotnet <source_anim.gr2> <official_model.gr2> <patched_model.gr2> <scale> <bones.csv> <output.gr2>` | 只缩放列出的骨骼位置曲线；`bone_launchpoint` 偏移由两模型实测，不硬编码；写后密集重采样验证 |

`gr2_uv_patch_dotnet` 的完整输入契约与退出码见导出的 `scripts/tools/gr2_uv_patch_dotnet/README.md`。它需要先匹配官方位置缓冲与原始 UV 才能发现 stride 和 UV 偏移，匹配不唯一会硬失败；没有这两份输入时只能作为源码参考。实验性、缺输入生产者和真实写回未验证是三条独立边界：源码与构建测试通过不等于已有可用输入，也不等于真实写回或游戏内验收通过。

这些工具不是 `FBX -> 3ds Max + Granny Exporter -> GR2` 的替代生产链，只用于受控修复/交换。写回成功、回读一致和契约通过都不等于游戏内蒙皮、动画或状态正确。

---

## 9. Mixamo 重定向与附件骨

两个工具都处理 `prepared_rig.json` + `prepared_rig.npz` 契约，不读写 GR2/FBX，也不生成 Blender 场景。`prepared_rig` 的生产者不在本公开包内；接收方需自备符合该契约的骨架与动画数组。

### 9.1 `aoe3_retarget_mixamo.py`

```powershell
python scripts/tools/aoe3_retarget_mixamo.py --source-model official.gr2 --source-anim official_anim.gr2 --source-sdk granny-sdk.json --rig-dir build\rig --out-dir build\rig_retarget --clip-name aoe3_chop --keyframes 41
```

- 固定使用内置的 Mixamo → 官方 Bip01 映射；不提供任意骨架映射。
- 需要三个 Granny 可执行文件：`granny_contract_dump_dotnet`、`granny_anim_dump_dotnet`、`granny_anim_binding_dotnet`。解析顺序为显式 `--contract-dump/--anim-dump/--anim-bind`、环境变量 `GRANNY_CONTRACT_DUMP/GRANNY_ANIM_DUMP/GRANNY_ANIM_BIND`、项目内 canonical `publish/` 路径；缺失会直接失败，不会自动构建。
- 采样走 `granny_anim_binding_dotnet --alias-bind`，即绑定假设模拟，不是真实 runtime 播放；源动作若不能按别名绑定，重定向结果不能当作有效采样。
- 输出目录必须尚不存在 prepared rig；写出 `prepared_rig.json/.npz`、`source_samples.json`、`source_duration.json` 与 `retarget_report.json`，并检查左手运动幅度。报告里的源路径是调用方输入路径，分享报告前应自行审查。
- 不做蒙皮、材质、GR2 导出或游戏内验收。

### 9.2 `aoe3_attachment_bone.py`

```powershell
python scripts/tools/aoe3_attachment_bone.py --rig-dir build\rig_retarget --out-dir build\rig_attach --bone-name mixamorig_BowGrip --rotation-bone mixamorig_WeaponLeft --position-bone mixamorig_LeftHand --parent-bone mixamorig_Root --clips aoe3_chop,rangedattack_a_2
```

新增骨骼的旋转取自 `--rotation-bone`、位置取自 `--position-bone`，父级为 `--parent-bone`；不在 `--clips` 内的动画使用首帧姿态重复。可用 `--merge-rig-dir` 合并另一份 rig 的指定 clip 动画。输出目录必须尚不存在 rig，报告写 `attachment_bone_report.json`。它只改 prepared rig 数据，不验证游戏内挂点、蒙皮或动画混合。

---

## 10. 完整 GR2 预部署门禁与 Granny 读取源码

### 10.1 门禁与批量契约

```powershell
python scripts/tools/gr2_predeploy_gate.py candidate.gr2 --contract contract.json --report artifacts\gate\candidate.json
python scripts/tools/run_gate_contracts.py scripts\<ASSET>\contracts --report-dir artifacts\gate\<ASSET>
```

`gr2_predeploy_gate.py` 的自制资产契约包含两类检查：

- **通用硬规则**：GR2 magic、`units_per_meter` 与设计尺寸、几何健康与导出顶点预算、UV、可选平滑法线、骨架自洽、动画策略、内嵌材质与 `.material`/纹理解析、`.dmg` 骨骼覆盖和可选 Havok 物理完整性。
- **同槽参照与专项契约**：`slot_reference` 的 art-tool basis/UPM、骨架、网格/材质映射和几何一致性，以及可选 `registration` 世界空间注册、`skin_semantics` 逐顶点蒙皮语义、`anim_pose_check` 真实 Granny 姿势比较。

`self-produced` 默认要求同槽已验证参照；没有参照时是 `known_unknown`，不是可自由推断的通过项。`official-byte-copy` 是不同的作用域，不能拿它绕过自制资产检查。主要字段、默认值和容差以工具 docstring 为准；模板见 `building_route_templates/`。

`run_gate_contracts.py` 读取目录内全部 `*.json`，每份必须有 `candidate`。`.ddt` 候选或 `"gate": "ddt"` 分派到 DDT 门禁，其余分派到 GR2 门禁；缺候选、工具异常或任一检查失败都会使批次失败。未指定 `--report-dir` 时报告写到 `artifacts/reports/gate/<contracts_dir_name>/`，退出码 0 仅表示本批静态契约全部通过。

### 10.2 七个 Granny 读取项目与构建

| 项目 | 读取内容 |
|---|---|
| `granny_contract_dump_dotnet` | art-tool basis、UPM、文件/模型/骨架契约 |
| `granny_mesh_contract_dump_dotnet` | 每网格名称、材质/骨骼绑定、顶点/三角面计数与完整骨架；支持 `--skeleton-only` |
| `granny_mesh_bounds_dotnet` | 网格顶点位置、包围盒、非有限值、退化三角形等几何健康数据 |
| `granny_material_name_dump_dotnet` | 内嵌材质、shader/effect、贴图与 map 链 |
| `granny_vertex_component_dump_dotnet` | 顶点分量、UV/tangent 等布局信息 |
| `granny_anim_dump_dotnet` | 动画、track group 与轨道数据；支持 `--output`、`--values` |
| `granny_obj_dump_dotnet` | 位置、法线、UV、面与可选 `--bones` 诊断 OBJ |

这些项目只需 .NET 8 SDK 即可**构建**，但处理真实 GR2 时必须以 `win-x86` 运行并加载接收方合法自备的兼容 32 位 `granny2.dll`。例如：

```powershell
# 输出到默认 bin/Release/net8.0/win-x86/publish；属性仅负责复制 DLL
dotnet publish scripts/tools/granny_contract_dump_dotnet/granny_contract_dump_dotnet.csproj -c Release -r win-x86 --self-contained true -p:GrannyDllPath="<FULL_PATH_TO_GRANNY2_DLL>"

# 门禁和供体审计使用的骨架工具路径是项目内 publish/
dotnet publish scripts/tools/granny_mesh_contract_dump_dotnet/granny_mesh_contract_dump_dotnet.csproj -c Release -r win-x86 --self-contained true -o scripts/tools/granny_mesh_contract_dump_dotnet/publish -p:GrannyDllPath="<FULL_PATH_TO_GRANNY2_DLL>"
```

其余五个读取项目可替换第一条命令的项目名。`gr2_predeploy_gate.py` 和 `donor_audit.py` 使用源码中列出的固定可执行文件路径，不会仅凭 `.csproj` 存在就完成真实检查；运行前应逐一发布所需工具并确认 DLL 在 exe 同目录或 `PATH`。`dotnet_tool.py` 的 `ensure_dotnet_tool(subdir, exe_name)` 是可复用 Python 构建辅助函数：先查默认 `bin/.../publish` 和项目 `publish/`，缺失时才执行 `dotnet publish`；它不是这些入口的自动构建保证。

### 10.3 路径与环境变量不可混用

| 配置 | 实际用途与优先级 |
|---|---|
| `AOE3_OFFICIAL_UNPACK` | **官方解包树的 Art 根目录**，不是 mod 根目录、BAR 目录或 DLL 路径。`donor_audit.py --art-root` 缺省读取它，显式 `--art-root` 优先；GR2 契约的 `official_art_root` 优先于它，用于官方纹理磁盘解析；animfile 的 `--official-unpack` 优先于它，用于本地官方引用回退。没有机器相关默认值。 |
| `GrannyDllPath` | 七个 Granny **读取项目**的可选 MSBuild 属性，把指定 DLL 以 `granny2.dll` 复制到构建/发布目录。省略则不复制；它不是运行时版本验证，也不适用于 mesh graft 项目。 |
| `GrannyRuntimePath` | **仅 `granny_mesh_graft_dotnet.csproj`** 的可选 MSBuild 属性，作用是把指定 DLL 复制到嫁接工具的构建/发布目录。不要把它写成 `GrannyDllPath` 的通用别名。 |
| `AOE3_GRANNY2_DLL` | `dotnet_tool.ensure_dotnet_tool` 在需要发布缺失工具时读取的环境变量，并转发为本条命令的 `GrannyDllPath`；也用于显式 opt-in 的真实 DLL 加载测试。C# 工具本身仍从 exe 同目录或 `PATH` 加载 DLL，它不是 `GRANNY_WEIGHT_DUMP`，也不会把 mesh graft 的属性自动改成 `GrannyRuntimePath`。 |
| `GRANNY_WEIGHT_DUMP` / `--weight-dump` | **仅 `skin_semantics_compare.py`** 用来选择权重 dump 可执行文件，而非 DLL。解析顺序为显式 `--weight-dump`、`GRANNY_WEIGHT_DUMP`、默认的 `granny_weight_dump_dotnet/bin/Release/net8.0/win-x86/publish/granny_weight_dump_dotnet.exe`；不会自动构建该 exe。 |

文件存在不代表 DLL 与输入容器兼容。真实读取、写回和采样必须另做冒烟与代表性资产验证。

---

## 11. 人物 mesh graft、weight dump、anim binding 与 skin semantics

### 11.1 网格嫁接

`granny_mesh_graft_dotnet` 通过兼容 Granny data-tree writer 写 GR2，是受控修复/交换工具，不替代正常 `FBX -> 3ds Max + Granny Exporter -> GR2` 生产链。模板保留宿主文件、骨架、模型、材质和选定绑定对象，几何来自 donor。所有输出必须是新文件，已存在输出会被拒绝。

```powershell
# 默认：按网格名匹配的单骨刚性模式
granny_mesh_graft_dotnet.exe template.gr2 donor.gr2 output.gr2

# 显式蒙皮：donor 名 -> template 索引；可选复制匹配骨架变换
granny_mesh_graft_dotnet.exe template.gr2 donor.gr2 output.gr2 --skinned donor_mesh_a:0,donor_mesh_b:1 [--skeleton]

# 单网格替换；可选位置缓冲用于定位 Position 数据，以及旋转/缩放/平移
granny_mesh_graft_dotnet.exe host.gr2 donor.gr2 output.gr2 --single HOST_MESH DONOR_MESH [x,y,z donor_positions.bin] [--scale factor] [--rot r00,...,r22]
```

`--skinned` 必须覆盖全部 template 网格，donor 的每根绑定骨都必须存在于 template 骨架；`--single` 保留其他宿主网格与宿主材质绑定。写出后的部分几何/绑定回读不等于部署验证，仍须独立运行契约、蒙皮和动画检查。

构建时只有该项目使用 `GrannyRuntimePath`：

```powershell
dotnet publish scripts/tools/granny_mesh_graft_dotnet/granny_mesh_graft_dotnet.csproj -c Release -r win-x86 --self-contained true -p:GrannyRuntimePath="<FULL_PATH_TO_GRANNY2_DLL>"
```

### 11.2 权重 dump、重映射与语义比较

```powershell
# 默认只读输入；每网格一个 CSV，另有 weight_dump_report.json
granny_weight_dump_dotnet.exe input.gr2 artifacts\weight_dump [reference.obj]

# 独立写回模式：仅限单网格、单 skeleton 等约束，输出必须尚不存在
granny_weight_dump_dotnet.exe input.gr2 --remap weights.json new-output.gr2

# 按骨名解析两个文件各自的局部绑定索引，再逐顶点比较权重多重集
python scripts/tools/skin_semantics_compare.py candidate.gr2 reference.gr2 --map "candidate_mesh=reference_mesh" --report artifacts\skin_semantics.json --weight-dump path\to\granny_weight_dump_dotnet.exe
```

CSV 的 `i0..i3` 是**该网格 binding 表的局部索引**，不是跨文件稳定骨名或全局骨架索引。必须结合报告中的 `binding_bones` 按骨名比较；相同数字权重和索引可能实际指向不同骨骼。dump 当前只读第一个 skeleton 且只支持 PWN343 四权重布局，布局不符会硬失败。`--remap` 是独立写入模式，不应与默认只读 dump 混为一谈。

weight dump 与 anim binding 项目都没有 `GrannyDllPath`/`GrannyRuntimePath` 复制项；按各自 README 发布后，将合法兼容 DLL 放在 exe 同目录或 `PATH`：

```powershell
dotnet publish scripts/tools/granny_weight_dump_dotnet/granny_weight_dump_dotnet.csproj -c Release -r win-x86 --self-contained true
dotnet publish scripts/tools/granny_anim_binding_dotnet/granny_anim_binding_dotnet.csproj -c Release -r win-x86 --self-contained true
```

### 11.3 动画绑定验证

```powershell
granny_anim_binding_dotnet.exe model.gr2 animation.gr2 --bones root,hand --times 0,0.5,1 --json artifacts\anim_binding.json
```

默认模式通过真实 Granny runtime 实例化模型、播放动画并采样姿势，不启动游戏。`--index-bind` 和 `--binary-search-bind` 是显式的**绑定假设模拟**，不能冒充真实 runtime 结果；`--alias-bind` 是需先验证别名契约的内存适配，`--rest-check` 检查所观察骨骼的位置和方向保持 rest。通用骨架应显式传 `--bones` 与 `--times`，不要沿用专用契约默认值。`--check` 是内置 16 站点 `bone_launchpoint` / `bone_hole_01` 专用检查，不是通用动画 schema。真实 runtime 姿势通过仍不证明蒙皮或游戏内表现，后者分别由 skin semantics 与实机验收覆盖。

---

## 12. 建筑供体审计与契约模板

```powershell
python scripts/tools/donor_audit.py <HOST_STEM> --art-root <OFFICIAL_ART> --report artifacts\donor_audit\report.json
# 或令 AOE3_OFFICIAL_UNPACK=<OFFICIAL_ART> 后省略 --art-root
```

审计直接遍历接收方提供的官方 Art 解包树，并结合 Granny 骨架/网格工具、Havok 解析和材质纹理图判定：

- `full_host`：骨架可读，且 damaged GR2、可解析 HKT、deathanim、至少一个建造阶段、材质图及供体自有纹理均满足检查，可作为唯一骨架/物理/动画宿主；供体子树之外的官方纹理仍可能标为未验证。
- `geometry_donor_only`：骨架和有效网格可读，但完整宿主条件有缺项；只贡献几何/纹理，骨架、HKT 和动画仍须来自同一个宿主。
- `insufficient`：主 GR2 缺失/不可读，或缺少可用骨架与网格摘要。

它还会记录 deathmodel、DMG、XML、外部未验证纹理等信息。缺失 Granny 工具会使骨架或网格摘要不可用，不能据此猜成 `full_host`。模板目录包含 `asset.json` 与 `main`、`con_stage3`、`damaged`、`deathmodel`、`deathanim` 契约。复制后替换 `<ASSET>`、`<HOST_STEM>`、`<OFFICIAL_ART>`、`<MOD_ART>`、`<REPO>`、`<REVISION>` 等占位符，填写真实尺寸、材质和已验收同槽 `slot_reference`；模板中的数值和 `known_unknown` 不是可直接部署的通用答案。damaged 模板的 `physics_required: true` 必须保留。

---

## 13. deploy_live：dry-run、apply 与 rollback

```powershell
# 默认 dry-run：运行门禁、解析目标并写报告，但不写 live mod
python scripts/tools/deploy_live.py --mod-root <MOD_ROOT> --manifest stage_manifest.json

# 明确 apply 才复制；也可使用一个或多个 SRC=DST，DST 必须是 mod 相对路径
python scripts/tools/deploy_live.py --mod-root <MOD_ROOT> --apply --manifest stage_manifest.json

# 回滚同样先 dry-run，再显式 apply
python scripts/tools/deploy_live.py --mod-root <MOD_ROOT> --rollback-from artifacts\reports\deploy_live\<STAMP>\deploy_report.json
python scripts/tools/deploy_live.py --mod-root <MOD_ROOT> --rollback-from artifacts\reports\deploy_live\<STAMP>\deploy_report.json --apply
```

stage manifest 格式为 `{"files": {"art/relative/file.gr2": {"source": "payload/file.gr2", "sha256": "<64 hex>"}}}`；相对 source 以 manifest 所在目录解析，源 SHA-256 不匹配会在写 live 前失败。`--mod-root` 必须显式给出且路径包含 `mods`，目标必须保持在其中；dry-run 仍会在仓库 `artifacts/reports/deploy_live/` 写门禁/部署报告。

- GR2/DDT 契约从 `scripts/*/contracts/*.json` 按 `candidate == 目标 live 路径` 匹配，门禁立即检查**当前源文件**，不是复用旧报告。无契约 GR2 只有命中官方哈希索引才可按 byte-copy 放行；该私有索引不随公开包提供，没有索引时不能假定此豁免可用。
- XML/animfile 与 `.material` 会执行对应 XML/CRLF/引用检查。`--strict-ddt`、`--strict-material` 分别把无 DDT 契约、缺材质字段从警告提升为拒绝；`--allow-animfile-issues` 会降级相关失败，不应作为常规绕过手段。
- apply 覆盖前备份每个精确目标文件，复制后回读 SHA-256。任何门禁拒绝都会使整次操作不写 live。
- 回滚只接受 `applied: true` 且 mod 根一致的报告，只恢复报告备份根内的精确备份，并要求当前 live 哈希仍等于先前候选哈希。它**不会删除 live 文件**：先前部署新建、没有备份的文件只报告 `ROLLBACK-NO-BACKUP`，需操作者审查后手动移除。

公开测试只在临时沙箱覆盖上述文件操作与拒绝逻辑，没有对真实游戏 mod 执行部署或回滚。静态门禁、复制和回滚成功均不等于游戏内验收。

---

## 14. BAR 与 animfile

`game_bar_files.py` 默认读取标准 Steam 游戏 Art 目录，也可通过 `AOE3_ART_DIR` 或 `--bar-root` 显式指定。`animfile_predeploy_gate.py` 的本地解包回退由 `AOE3_OFFICIAL_UNPACK` 或 `--official-unpack` 提供；显式参数优先。

```powershell
# 只建立 BAR 路径索引
python scripts/tools/game_bar_files.py --list --bar-root <GAME_ART_BAR_DIR>

# 提取指定资源；输出必须位于当前工作目录的 artifacts/ 内
python scripts/tools/game_bar_files.py --needle <NAME_PART> --ext .ddt --bar-root <GAME_ART_BAR_DIR> --out-dir artifacts\bar_extract

# 检查 animfile；按需省略 --bar-root 以使用默认游戏目录
python scripts/tools/animfile_predeploy_gate.py candidate.xml --mod-root <MOD_ROOT> --bar-root <GAME_ART_BAR_DIR>

# 无 BAR 的纯本地检查；缺失的官方引用会正确报 MISSING
python scripts/tools/animfile_predeploy_gate.py candidate.xml --mod-root <MOD_ROOT> --no-bars
```

提取输出目录会先规范化，越界、尚不存在的越界目录和 `..` 逃逸都会被拒绝。animfile 的 CRLF、组件、submodel 和 attachment 检查只是静态门禁，最终动画和挂接仍须实机验收。

---

## 15. Havok tagfile 自检

```powershell
python scripts/tools/havok_tagfile.py input.hkt --selftest
python scripts/tools/havok_tagfile.py input.hkt artifacts\havok_report.json
```

解析器依据 TYPE/ITEM 元数据读取，不凭固定偏移猜刚体位置。合成测试只覆盖最小合法类型与项目记录，不证明所有 Havok 2018 变体都已兼容，也不提供 HKT 生成或游戏物理验收。

---

## 16. DCC 互斥队列

`run_dcc_queued.ps1` 用 Windows 本地互斥锁序列化 Blender/3ds Max 工作，避免多个 AI 或脚本同时操作同一 DCC。作业 JSON 示例：

```json
{
  "cwd": "<JOB_DIR>",
  "label": "example-job",
  "program": "<DCC_EXE>",
  "arguments": ["--background", "<INPUT_BLEND>", "--python", "<SCRIPT_PY>"],
  "log": "<JOB_DIR>\\child.log"
}
```

运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/tools/run_dcc_queued.ps1 -JobFile <JOB_JSON> -QueueTimeoutSeconds 3600
```

队列记录写到作业 `cwd` 下的 `artifacts/reports/dcc_queue/`。它不会终止正在运行的外部 Blender 或 3ds Max 进程；超时或子进程非零退出都会失败并保留记录。

---

## 17. 验证与分发边界

本候选已收编完整 GR2 预部署门禁、Granny `.NET` 读写源码、Blender 基础检查/烘焙/预览脚本、GR2 OBJ/连通块编辑、GR2 模型与 UV/动画写回源码、Mixamo 重定向与附件骨、人物嫁接/权重/动画绑定/蒙皮语义工具、部署与受限回滚、建筑供体审计和模板，但“已收编”只表示公开源码与合成测试闭包已审核，不表示所有真实输入都已验证：

- 合成 GR2 占位文件、假 dump、假动画采样报告和源码闭包测试，不证明真实 Granny 读取、GR2 写回、权重 remap 或动画 runtime 采样通过。
- 无 DLL 构建、假 DLL 复制和 opt-in DLL 加载探针是三个不同层级；即使真实 DLL 加载成功，也不等于真实 GR2 解析或写回成功。
- Blender 脚本测试在没有本机 Blender 或无头图形后端时跳过；跳过不等于通过。AO 烘焙和预览渲染只证明本机 Blender 能出图，不证明 DDT、材质或游戏内表现正确。
- `gr2_uv_patch_dotnet` 是实验性工具，本包没有 `official_uv.bin` 和 `uv_writes` 的生产者；缺少这两份输入时它不能端到端运行。
- 部署测试的临时 `mods` 沙箱不等于真实 mod；任何静态 `PASS`、dry-run、apply 或 rollback 成功都不等于游戏内视觉、蒙皮、动画、物理和状态兼容。
- 真实验证由接收方在合法自备的兼容 32 位 Granny 运行时、代表性输入、独立回读和受控游戏环境中完成，并遵循[验收清单](ACCEPTANCE_CHECKLIST_ZH.md)。

本包**不分发** `blender_gr2_importer`：该上游项目未声明 LICENSE，并依赖 Divine、rootreader 与 `granny2.dll`，授权和运行时边界不明确。接收方如需使用，应自行取得上游并独立评估许可与兼容性；本包其他工具不构成该导入器的替代或授权。

本包不包含游戏解包文件、官方 GR2/DDT/HKT/BAR、人物 GLB/FBX、个人路径、完整会话、Blender、3ds Max、Granny 运行时或导出器，也不包含任何 Granny 工具编译产物。Granny 仅提供 P/Invoke 源码，接收方须合法自备兼容 32 位 `granny2.dll`。第三方组件与外部软件权利边界统一见[第三方组件说明](../THIRD_PARTY_NOTICES.md)。

自有代码采用根目录 [MIT 许可证](../LICENSE)；`docs/`（含本文）、`cases/`、`prompts/` 的自有文档、案例与提示词采用 [CC BY 4.0](../LICENSE-docs.md)。这些许可证不覆盖或替换第三方组件、外部软件、游戏资产与 Granny 的各自条款，也不授予未包含内容的再分发权利。
