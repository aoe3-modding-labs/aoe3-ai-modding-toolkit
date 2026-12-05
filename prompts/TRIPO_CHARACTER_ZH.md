# Tripo 人物生成提示词模板

本模板面向 **Kimi Web 的 TripoAI 插件** 人物源模生成。核心原则是：**在生成端花低成本抽到完整、水密、易绑骨的源模，绝对不在残缺的高密三角网上用脚本做无限局部手术。**

---

## 一、生成前必守的四条纪律

1. **必须配合参考图锁轮廓**：人物造型、服饰与帽盔不要靠纯文字转述接力；优先准备正面、侧面、3/4 视角的参考图一起作为唯一视觉基准，先定大轮廓再定纹样。
2. **明确分离独立附件**：武器、可更换头盔/帽饰、以及骑兵/武将的**独立动态披风**，尽量不让 Tripo 直接和主体手臂或肩甲粘成一体。
3. **严格禁止网页端局部框选重绘/改帽**：对已经成形的 GLB 在网页端做局部框选改帽或擦除，极易制造上万个微碎岛、撕裂额头/后脑、并拼出多种贴图分辨率混杂的“弗兰肯斯坦网格”。需要大改造型时，保留参考图并整个人重新生成。
4. **超过 1 处重大缺陷即重抽**：拿到的 GLB 必须先过 `scripts/tools/tripo_character_intake_gate.py`。若需要同时重做帽子、补脸/后脑、拆披风和修手，直接退回重生成，不做修补。

---

## 二、可复制英文 Tripo 提示词骨架

将方括号 `[...]` 替换为你的历史时代、服饰、装甲、配色与面部特征后提交给 Tripo：

```text
Full-body [historical era and region, e.g., 16th-century Joseon/Ming] [unit role, e.g., armored infantryman / cavalry commander] character, matching the attached front and side reference images.

CRITICAL GEOMETRY & RIGGING CONSTRAINTS:
- Standard symmetrical A-pose (arms angled ~35-45 degrees away from torso, legs clearly separated with clean air gap between inner thighs and boots).
- Empty open hands with clear five-finger separation and realistic human palm proportions; NO weapon, NO shield, NO reins held in hands.
- Watertight solid closed manifold mesh throughout, thick solid sleeve openings and tunic hems, NO paper-thin single-sided shells or floating flaps.
- Full 360-degree sculpted head, ears, back of skull, and neck beneath any headgear; forehead, eyebrows, and eyes must remain clearly visible from a high 42-degree isometric RTS camera angle.
- Uniform single-atlas UV layout and crisp PBR BaseColor texture (no baked text/watermarks, no mismatched patchy edits).

COSTUME & SILHOUETTE:
- [Headgear description, e.g., wide-brimmed black felt military hat with chin strap, sitting cleanly above the brow]
- [Torso/armor description, e.g., brigandine lamellar coat / layered robe with clear collar and waist belt]
- [Legwear/boots description, e.g., trousers tucked into knee-high riding boots]
- [Optional cape rule: omit long flowing cloak OR keep only a short minimal collar stub so a separate dynamic cape can be attached later; do NOT wrap heavy cape geometry around the shoulders or arms]
```

### 针对步兵与骑兵的补充要点

- **步兵（如长枪兵 / 弓手）**：确保两脚站立在同一水平面且脚尖朝向一致（面向正前方），手掌保持适度自然展开或轻握空心拳势，方便后续挂载独立弓、刀或长杆武器。
- **骑兵 / 武将**：尽量生成站立标准 A-Pose（跨坐姿在后续绑骨阶段再贴合马匹），避免生成垂至小腿以下的窄硬直筒长袍导致上马绑骨撕扯大腿，也避免生成与手臂/腰胯紧贴粘连的箭壶或大块悬垂裙摆。

---

## 三、根据门禁失败项反推重生成修正

当 `scripts/tools/tripo_character_intake_gate.py` 返回 `FAIL_REGENERATE` 或 `WARN_REVIEW` 时，按对应检查项修改提示词重生成：

| 门禁异常检查项 | 典型源模缺陷 | 下一轮生成修正方向 |
|---|---|---|
| `micro_shard_debris` | 局部框选改帽产生大量悬浮碎面 | 严禁局部编辑；重新整人生成并删掉会诱发悬浮细碎饰品的复杂流苏/尖刺描述 |
| `head_zone_watertightness` / `anatomy_proportions` | 仅正面有脸像薄面具、缺后脑、帽檐压死五官 | 强化 `full 360-degree sculpted head and ears beneath the hat` 与 `clearly visible forehead and eyes from 42-degree high angle`，并在参考图中抬高帽檐 |
| `body_watertightness_and_holes` / `visual_backface_exposure` | 单面纸片衣袖/下摆、领口黑洞露出洋红背面 | 强化 `watertight closed solid manifold geometry, thick solid sleeves and skirt hem, no single-sided shells` |
| `uv_and_texture_completeness` | 多图元贴图尺寸差 2 倍以上或零面积 UV | 放弃多次局部拼接编辑，整人重抽单一网格/一致贴图尺寸的干净导出 |
| `rigging_pose_and_separability` | 双臂夹紧躯干、连体武器、厚披风连体膨胀 | 强化 `symmetrical A-pose, empty hands, arms cleanly separated from torso, NO weapon, NO bulky cape` |
