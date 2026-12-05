# granny_weight_dump_dotnet

逐顶点蒙皮权重 dump（AoE3 DE GR2）。默认 dump 模式只读，不修改输入文件。

## 输出契约

每个网格输出独立 CSV，汇总报告记录该网格自己的绑定表。下游必须按骨名
解析权重，不能把网格局部索引当作跨文件稳定标识。

## 依赖

- 32 位进程（`win-x86`）
- `granny2.dll`：Granny 2.11.8 runtime，`672256` 字节，放在 exe 同目录或 PATH
- 构建需要 .NET 8 SDK；publish 为 self-contained 时运行不需要装 runtime

3ds Max `stdplugs` 自带的 2007 年 DLL（`441399` 字节）读不了 AoE3 DE 容器。

## 构建

```powershell
dotnet publish .\granny_weight_dump_dotnet.csproj `
  -c Release -r win-x86 --self-contained true `
  -o .\bin\Release\net8.0\win-x86\publish
```

## 用法

```powershell
granny_weight_dump_dotnet.exe <in.gr2> <out_dir> [reference.obj]
```

- `<out_dir>` 会自动创建
- 可选的 `reference.obj` 用于逐网格比较顶点位置，接受 `g` 和 `o` 分组。提供 OBJ 后，
  每个 GR2 网格都必须有对应的非空顶点组且数量一致，否则硬失败；未提供 OBJ 时报告
  `position_compare_note="not requested"`，不会把未执行的比较标为 `compared`。

调试模式（一般不使用）：

```powershell
granny_weight_dump_dotnet.exe <in.gr2> probe
granny_weight_dump_dotnet.exe <in.gr2> probemesh
```

独立的权重重映射模式（要求单网格、单 skeleton，权重和为 255，且顶点位置匹配）：

```powershell
granny_weight_dump_dotnet.exe <in.gr2> --remap weights.json <new-output.gr2>
```

## 输出

每个网格一个 CSV：

```csv
vertex,w0,w1,w2,w3,i0,i1,i2,i3
1,255,0,0,0,0,0,0,0
2,128,127,0,0,3,4,0,0
```

- `vertex` 从 1 开始
- 权重是 u8（0–255）
- `i0..i3` 是**该网格 binding 表的索引**，不是骨名

一份汇总报告 `weight_dump_report.json`：

- `meshes[].binding_bones`：绑定表骨名，按表顺序
- `meshes[].material_names`：材质名
- `meshes[].weight_sum_histogram`：权重和分布
- `meshes[].out_of_range_weighted_indices`：越界加权索引数
- `meshes[].position_max_delta_vs_obj`：与参考 OBJ 的最大位置偏差
- `meshes[].csv`：CSV 路径

## 关键规则

**不能跨文件按索引搬权重。** Max 的 Granny 导出器会删除未使用的绑定并重新编号，
同一个索引在另一个文件里可能指向完全不同的骨。要搬就按骨名搬，
并用 `skin_semantics_compare.py` 做逐顶点 `(骨名, 权重)` 多重集比较。

`--remap` 每顶点最多接受 4 个正权重影响；超过 4 个会在读取输入 GR2、清理顶点槽位
或创建输出目录之前硬失败，不会静默截断，也不会进入原生写回。

顶点对应关系先完整计算再修改任何槽位：数量相同且逐索引位置一致时使用 `index`；
否则仅在位置唯一匹配时使用 `unique-position`。非索引路径遇到多个相同/容差内候选会
明确报告 `ambiguous duplicate position` 并失败，禁止任意选择第一个。成功报告的
`matching_mode` 记录实际使用的模式。

## 限制

- 只读第一个 skeleton
- 只支持 PWN343 顶点布局（4 权重 + 4 索引）；布局变化会硬失败，不会静默读错
- dump 模式不修改输入；`--remap` 是独立的单网格、单 skeleton 写回模式，拒绝覆盖输出
- 输出 CSV 带 UTF-8 BOM，供下游按 `utf-8-sig` 读取

## 验证边界

公开测试使用临时目录中的合成 CSV、报告和假 dump 可执行脚本，不需要真实
Granny 运行时。真实 GR2 的读取、重映射与写回仍须使用接收方自备的兼容运行时
和独立输入另行验证；本源码包不包含 DLL、编译产物或游戏资产。

## 下游

- `scripts/tools/skin_semantics_compare.py`
- `scripts/tools/gr2_predeploy_gate.py`（权重语义检查）
