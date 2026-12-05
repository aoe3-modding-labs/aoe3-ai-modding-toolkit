# AoE3 AI Modding Toolkit

面向使用 AI 制作《Age of Empires III: Definitive Edition》自定义资产的开发者。这里沉淀的是可复用的生产决策、验证规则、提示词和代表案例，不是某个资产的版本记录，也不是原始工作仓库的整包镜像。

当前 `0.4.0-candidate` 包含两条生产路线、AI 协作规范、五个正反案例，以及带合成测试的 Tripo/AI 人物源模准入门禁和通用工具。除 DDT、GR2、BAR/animfile、Havok 与 DCC 基础工具外，本候选收编了完整 GR2 预部署门禁与批量契约运行器、Granny 源码工具、Blender 基础检查/烘焙/预览脚本、GR2 模型与 UV/动画写回源码、Mixamo 动作重定向与附件骨工具、人物网格嫁接/权重/动画绑定/蒙皮语义工具、受控部署与回滚、建筑供体审计及契约模板。建筑和人物的源模生产链不同，但在 GR2 之后共用验证、部署、实机验收和发布纪律。

## 先读什么

| 任务 | 入口 |
|---|---|
| 了解完整生产路线 | [双轨工作流](docs/WORKFLOWS_ZH.md) |
| 生成或接入 Tripo/AI 人物 | [人物源模准入门禁](docs/INTAKE_GATE_ZH.md) + [Tripo 提示词](prompts/TRIPO_CHARACTER_ZH.md) + [审图审查提示词](prompts/INTAKE_REVIEW_ZH.md) |
| 让 AI 接一个新资产 | [资产需求模板](prompts/ASSET_REQUEST_ZH.md) + [AI 协作规范](docs/AI_COLLABORATION_ZH.md) |
| 排查模型、骨骼、材质或状态故障 | [跨资产踩坑手册](docs/PITFALLS_ZH.md) |
| 验收、部署或发布 | [验收清单](docs/ACCEPTANCE_CHECKLIST_ZH.md) |
| 在 Blender 中检查 `.blend`/FBX、烘焙 AO 或预览网格 | [Blender 基础工具](docs/TOOLING_ZH.md#6-blender-基础脚本) |
| 编辑 GR2 模型、UV、骨骼名或动画，或做 Mixamo 重定向 | [GR2 编辑与人物重定向](docs/TOOLING_ZH.md) |
| 安装并运行公开工具 | [工具与依赖](docs/TOOLING_ZH.md) |

AI 编程助手先读 `AGENTS.md`（或同源生成的 `CLAUDE.md`），再按任务加载对应文件。不要一次读完全部案例。

## 两条路线，不混用前置门禁

```text
建筑：需求 -> 官方宿主审计 -> 几何派生 -> UV/PBR -> 状态与物理 -> GR2
人物：Kimi Web TripoAI -> GLB -> 源模门禁 -> 人工审图 + 明确 GO
     -> 分部件优化 -> 官方宿主绑骨/嫁接 -> 官方动作 -> GR2
共用：GR2/DDT/Material/XML 契约 -> dry-run -> 显式部署
     -> 游戏内验收 -> 不可变发布包
```

- 建筑优先从状态完整的官方建筑派生，不套人物 Tripo 门禁。
- 人物源模不合格时退回生成端，不用脚本在残破高密三角网上无限补丁。
- Blender-MCP 是建模和检查接口，不是 GR2 转换器。最终交接仍是 `FBX -> 3ds Max + AoE3 Granny Exporter -> GR2`。
- 自动门禁全绿不等于视觉或运行时通过；最终版本必须由人在游戏中验收。

## 案例导航

| 案例 | 主要经验 | 证据边界 |
|---|---|---|
| [高丽贵族武馆](cases/GORYEO_MARTIAL_HALL_ZH.md) | 官方供体、原生 Havok 受损、单宿主规则 | Age2/Age4 主模与原生受损链已实机验收 |
| [花郎弓手](cases/HUALANG_ARCHER_ZH.md) | 官方骨架、分外观、静态绑姿与动画轨道解耦 | 基础/升级外观及 19 套动画绑定已验证并验收 |
| [骑兵武将动态披风](cases/MOUNTED_COMMANDER_CAPES_ZH.md) | 骑兵宿主、独立附件、共享运行闭包 | 四个已验收案例；具体网格参数不是通用模板 |
| [李自成候选止损](cases/TRIPO_SOURCE_REJECTION_ZH.md) | 源模否决、参考图锚定、缺陷优先审图 | 未验收、已停滞，只作为反向案例 |
| [日本天守阁破坏链](cases/JAPANESE_CASTLE_BOUNDARIES_ZH.md) | 失败候选、状态/物理配套、未决推断边界 | 早期自制破坏路线未通过；后续正式版是另一条供体路线 |

## 已收编的通用工具

- **DDT**：BC1/BC3 编码与解码、DDT 内容门禁、DXT1 回读。
- **GR2 基础读取**：官方 `b867b0ca` 容器的类型树、包围盒和三角面读取；这批纯 Python 读取器不支持 3ds Max 压缩输出。
- **GR2 预部署门禁**：`gr2_predeploy_gate.py` 覆盖通用硬规则、同槽参照、骨架/几何/材质/物理、蒙皮语义和动画姿势契约；`run_gate_contracts.py` 批量执行 GR2/DDT 契约。
- **Blender 基础**：`inspect_blend_contract.py`、`inspect_fbx_uv_layers.py` 与 `count_blend_polys.py` 只读报告 `.blend`/FBX 的几何、材质、UV、骨架和面数；`normalize_transform.py` 把旋转/缩放烘进网格并把最低点抬到 Z=0；`bake_uv_ao.py` 用 Cycles 烘焙 UV AO；`quick_obj_preview.py` 输出多视角 Workbench 预览。它们都在 Blender 内运行，不是 GR2 转换器。
- **GR2 模型与 UV/动画编辑**：`gr2_obj_io.py` 解析 Granny OBJ dump，`gr2_part_edit.py` 做连通块 census/grow/参数生成，`gr2_island_atlas.py` 渲染岛屿标注审阅图；`gr2_vertex_patch_dotnet/`、`gr2_units_rescale_dotnet/`、`gr2_scale_dotnet/`、`gr2_uv_patch_dotnet/`、`gr2_bone_rename_dotnet/`、`granny_anim_split_dotnet/`、`granny_anim_merge_dotnet/` 与 `gr2_anim_scale_dotnet/` 是 .NET 8 / `win-x86` 写回源码。`gr2_uv_patch_dotnet` 为实验性工具，且本包没有 `official_uv.bin` 与 `uv_writes` 的生产者。
- **人物重定向与附件骨**：`aoe3_retarget_mixamo.py` 把官方 Bip01 动作重定向到 Mixamo 命名的 `prepared_rig.json/.npz`；`aoe3_attachment_bone.py` 在该契约上增加一根旋转、位置分别取自不同骨骼的辅助骨。两者只处理 prepared rig，不生成 GR2/FBX。
- **Granny .NET 源码**：七类契约/网格/材质/顶点/动画/OBJ 读取工具，以及人物 mesh graft、weight dump、anim binding；`skin_semantics_compare.py` 按骨名而非局部数字索引比较蒙皮语义。仅源码，接收方合法自备兼容 32 位 `granny2.dll`。
- **受控部署**：`deploy_live.py` 默认 dry-run，显式 `--apply` 才写入；提供门禁、精确文件备份、SHA-256 回读和基于已应用报告的回滚。
- **建筑供体**：`donor_audit.py` 在建模前区分 `full_host`、`geometry_donor_only` 和 `insufficient`；`building_route_templates/` 提供各状态契约起点。
- **BAR / animfile**：官方 BAR 索引与提取、XML 引用和 CRLF 门禁。
- **Havok**：2018 tagfile 元数据解析与自检。
- **DCC**：Windows PowerShell 的 Blender/3ds Max 任务互斥排队。

具体命令、格式边界和第三方依赖见[工具与依赖](docs/TOOLING_ZH.md)及[第三方组件说明](THIRD_PARTY_NOTICES.md)。公开测试使用合成夹具、假工具或源码构建检查；它们不等于真实 Granny 读写/动画采样通过，更不等于游戏内验收。

## 五分钟运行人物门禁

需要 Python 3.10+；正式渲染审图还需要本机 Blender。PowerShell 示例：

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest scripts/tools/tests/test_tripo_character_intake_gate.py -q
.\.venv\Scripts\python scripts/tools/tripo_character_intake_gate.py path\to\source.glb --out-dir artifacts\intake_gate\review
```

工具只读源 GLB，输出 JSON 报告和八视角 `intake_sheet.jpg`。`PASS` 之后仍要人工找缺陷并取得明确 GO；`FAIL_REGENERATE` 必须停止减面、改模、贴图重烤和绑骨。`--no-render` 只能用于初筛。

## 分发边界

本包不包含游戏解包文件、官方 GR2/DDT/HKT、生成的人物 GLB/FBX、完整会话转录、个人路径、本机 release、3ds Max、Granny 运行时或导出器，也不包含 Granny 工具的 DLL/EXE 构建产物。Granny 相关项目仅提供源码；接收方自行准备并合法使用兼容 32 位 `granny2.dll`、其他外部软件与资产。

本包**不分发** `blender_gr2_importer`：该上游项目未声明 LICENSE，且依赖 Divine、rootreader 与 `granny2.dll`，授权和运行时边界不明确。需要把 GR2 导入 Blender 时，请自行取得上游组件并独立评估其许可与兼容性，不要把本包其他工具视为该导入器的替代或授权。

GR2 写回工具（顶点、UV、单位、比例、骨骼名、动画拆合与缩放）只提供经过源码闭包和合成契约检查的候选实现。**真实 GR2 写回、UV 回读、动画采样与游戏内验收均未在公开包内验证**；`gr2_uv_patch_dotnet` 还必须由调用方自行生成原始 UV 与 `uv_writes` 输入。

未收编的工具不代表没有价值，只表示它们尚未完成公开版所需的最小依赖、授权和干净环境验证。案例中的数字是特定资产的实测结果，不应直接变成所有资产的阈值。

## 许可证

本包自有代码（包括 `scripts/` 下的源码与测试）采用根目录 [MIT 许可证](LICENSE)。自有文档、案例与提示词，包括 `docs/`、`cases/`、`prompts/` 以及本 README 和其他说明文档，采用 [Creative Commons Attribution 4.0 International](LICENSE-docs.md)（CC BY 4.0）；分享或改编这些内容时须遵守其署名、许可声明与修改标注等条款。

第三方软件、游戏资产和 Granny 组件不随上述许可证重新授权，仍适用各自条款；本包未包含的游戏资产与 Granny 运行时或导出器也不会因 MIT 或 CC BY 4.0 而获得使用或再分发授权。详见[第三方组件说明](THIRD_PARTY_NOTICES.md)。
