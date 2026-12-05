# AI Agent Routing

本仓库是 AoE3 DE AI 资产制作经验与精选工具库。默认只读取任务所需文件，不加载全部案例。

## 路由

- 新资产：先读 `docs/WORKFLOWS_ZH.md` 和 `prompts/ASSET_REQUEST_ZH.md`，按建筑或人物选择路线。
- 新 Tripo/AI 人物：再读 `docs/INTAKE_GATE_ZH.md`；运行 `python scripts/tools/tripo_character_intake_gate.py <source.glb>`，缺陷优先审查 `intake_sheet.jpg`，取得用户明确 GO 后才能减面、改模、贴图重烤或绑骨。
- 建筑：沿官方宿主派生路线；建模前直接测量宿主的骨架、物理、动画、建造状态和材质图。不要对建筑运行人物门禁。
- 故障排查：按症状查 `docs/PITFALLS_ZH.md`，再读相关案例。案例只证明其实际验收过的那一段。
- 部署与发布：读 `docs/ACCEPTANCE_CHECKLIST_ZH.md`。没有本机工具时先说明缺口，不假装已执行。
- DDT、GR2、BAR、animfile、Havok 或 DCC 工具任务：读 `docs/TOOLING_ZH.md`，先确认格式支持与外部运行时边界，再运行对应合成测试。
- Blender 内检查 `.blend`/FBX、烘焙 AO、归一变换、OBJ 预览或统计面数：读 `docs/TOOLING_ZH.md` 第 6 节；这些脚本必须用 Blender 后台运行，只做检查/烘焙，不是 GR2 转换器。
- GR2 模型/UV/骨骼名/动画写回，或由 GR2 OBJ dump 做连通块编辑：读 `docs/TOOLING_ZH.md` 第 7–8 节。写回工具是 .NET 源码，必须自行准备合法 32 位 `granny2.dll`；真实写回未在公开包内验证。`gr2_uv_patch_dotnet` 是实验性工具且缺输入生产者。
- Mixamo 动作重定向或附件骨：读 `docs/TOOLING_ZH.md` 第 9 节；只处理 `prepared_rig.json/.npz` 契约，不生成 GR2/FBX。
- `blender_gr2_importer` 不随公开包分发：上游未声明 LICENSE，且依赖 Divine、rootreader 与 `granny2.dll`。不要把该目录当作可用入口。
- GR2 预部署与批量契约：使用 `gr2_predeploy_gate.py` / `run_gate_contracts.py`；人物网格嫁接、权重 dump、动画绑定和蒙皮语义比较分别使用对应 Granny/.NET 与 Python 工具。先读 `docs/TOOLING_ZH.md`，真实 Granny 操作前自行准备合法兼容的 32 位 DLL。
- 建筑供体审计：建模前运行 `donor_audit.py`，从 `building_route_templates/` 复制并填写契约模板；`full_host` 只是生产准入，不是游戏内验收。
- live 部署与回滚：只走 `deploy_live.py`，先默认 dry-run，再显式 `--apply`；回滚也从已应用报告先 dry-run。具体限制见 `docs/TOOLING_ZH.md`。
- 修改公开工具：读 `docs/TOOLING_ZH.md`，运行 `scripts/tools/tests/` 中对应测试。测试夹具必须合成生成，不提交游戏或人物二进制。

## 不可破坏的规则

1. 推断必须标为未验证，不能成为后续决策的事实基础。优先直接测量序列化产物。
2. `FAIL_REGENERATE` 是硬停止：退回 Tripo 重生成，不用 Blender 或脚本急救残缺源模。
3. 自动 `PASS` 不是用户批准，也不是游戏内验收。合成测试、假 dump 工具、无 DLL 源码构建和假 DLL 复制检查只证明其覆盖的逻辑；真实 Granny 读写/采样与游戏内兼容性必须另测。人工审图必须找缺陷，不能替数值门禁走过场。
4. 已认可主体的“微调”不等于可以重造雕塑、替换宿主、改变比例或重写生产链。
5. 一个状态只能有一个骨架/物理/动画宿主；其他供体只贡献几何或贴图。
6. 预算看最终 GR2 的真实导出顶点、索引、骨骼绑定与动画，不看 Blender 对象数或源 GLB 顶点数猜结论。
7. live 写入必须显式给出 mod 根目录，先 dry-run，明确 apply 后才写入；覆盖前备份精确文件，写后回读 SHA-256。
8. 未通过游戏内验收，不创建正式 release，不更新当前正式版本指针。
9. 不把个人路径、账号标识、访问令牌、会话原文、游戏解包资产或第三方受限二进制提交到本仓库。Granny 只分发调用源码；接收方合法自备兼容 32 位 DLL，不随包携带 `granny2.dll` 或编译产物。
10. 缺少授权、依赖或验证时，明确列为边界，不用复制整个私有工作区来补齐表面完整性。
11. 不把上游许可证未声明的 `blender_gr2_importer` 加回公开包。该导入器还依赖 Divine、rootreader 与 `granny2.dll`；如需使用，由接收方自行取得上游并独立评估授权与运行时。
12. GR2 写回工具的源码闭包、无 DLL 构建和合成契约测试不等于真实写回。未在代表性 GR2 上回读并完成游戏内验收前，不把 `gr2_vertex_patch_dotnet`、`gr2_uv_patch_dotnet`、`gr2_units_rescale_dotnet`、`gr2_scale_dotnet`、`gr2_bone_rename_dotnet`、`granny_anim_split_dotnet`、`granny_anim_merge_dotnet` 或 `gr2_anim_scale_dotnet` 的结果写成已验证。

## 文档分层

- `docs/`：当前可迁移规则。
- `cases/`：有明确证据边界的正反案例，不承担实时资产状态。
- `prompts/`：可复制模板。
- `scripts/tools/`：已单独审核的公开工具。

新增经验先写成“现象 -> 直接证据 -> 根因 -> 最小修复 -> 验证 -> 未决项”。重复事故应同时落成自动断言或测试，而不是只增加一段提醒。
