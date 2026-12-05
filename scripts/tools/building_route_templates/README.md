# 建筑供体路线契约模板

从 goryeo_martial_hall 已验证契约泛化而来（2026-10-12）。新建筑复制本目录全部文件到
`scripts/<ASSET>/contracts/`（契约）和 `scripts/<ASSET>/asset.json`，替换占位符：

| 占位符 | 含义 |
|---|---|
| `<ASSET>` | 新资产 stem，如 `goryeo_martial_hall` |
| `<HOST_STEM>` | 宿主官方建筑 stem，如 `japan_dojo_age2` |
| `<OFFICIAL_ART>` | 官方解包树的 Art 目录绝对路径 |
| `<MOD_ART>` | live mod 的 art 目录绝对路径 |
| `<REPO>` | 仓库根绝对路径 |
| `<REVISION>` | 当前修订候选目录名（如 `age2_native_damage_v1`） |

规则速记（详见[建筑供体路线工作流](../../../docs/WORKFLOWS_ZH.md)）：

1. 建模前必须 `python scripts/tools/donor_audit.py <HOST_STEM> --art-root <OFFICIAL_ART>` 判定为 `full_host`；也可用 `AOE3_OFFICIAL_UNPACK` 指定同一目录。
2. damaged 契约必须保留 `physics_required: true`——没有匹配 Havok 物理的损坏态
   不是 DE 原生水准（2026-10-10 实机否决教训，已固化为门禁字段）。
3. 骨架/物理/动画只允许一个来源（宿主）；几何/贴图可以有多个来源（几何供体）。
4. 每份契约的 `slot_reference` 指向同一槽位上一份已验收文件；没有已验收参照
   的槽位 = known_unknown，门禁默认拒绝。
