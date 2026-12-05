# gr2_uv_patch_dotnet

**实验性工具。** 只分发源码；真实 Granny 写回和游戏内兼容性未在公开包内验证。

改一个 GR2 网格的 `TextureCoordinates0` UV 对：经 Granny SDK 数据树原位修改后写出。
位置、法线、切线、拓扑、权重都不动。

## 输入契约

```text
gr2_uv_patch_dotnet <official.gr2> <params.json> <official_positions.bin> <official_uv.bin> <output.gr2>
```

| 输入 | 契约 |
|---|---|
| `official.gr2` | 源 GR2；目标网格必须与 `official_positions.bin` 逐顶点一致 |
| `params.json` | 见下；字段名区分大小写（`IncludeFields` 反序列化） |
| `official_positions.bin` | 小端 float32，`vertex_count * 3` 个值（xyz） |
| `official_uv.bin` | 小端 float32，`vertex_count * 2` 个值（uv），必须是同一网格的原始 UV |
| `output.gr2` | 必须不存在；工具拒绝覆盖 |

`params.json`：

```json
{
  "mesh": "mesh_name",
  "vertex_count": 1234,
  "uv_writes": [
    {"index": 0, "uv": [0.25, 0.75]}
  ]
}
```

约束：`mesh` 非空；`vertex_count > 0`；`uv_writes` 至少一项；`index` 在
`[0, vertex_count)` 内且不得重复；每项 `uv` 必须是两个有限浮点数。
工具通过匹配位置发现顶点缓冲/stride，再通过匹配 `official_uv.bin` 发现 UV 分量偏移；
匹配必须唯一，否则硬失败。

## 输入生产者现状（重要）

- `official_positions.bin`：本包的 `scripts/tools/gr2_part_edit.py params` 可以生成同格式的 float32 xyz；其他上游生成脚本不在本包内。
- `official_uv.bin` 与 `uv_writes`：**本仓库没有生产者**。需要调用方自行从官方网格
  dump UV（例如经 `granny_mesh_contract_dump_dotnet` 的 JSON 再转 float32 对），并按
  同一顶点顺序生成 `uv_writes`。
- 因此该工具不是端到端可直接运行的产线工具；缺少上述输入时只能作为源码参考。

## 构建

```powershell
dotnet publish .\gr2_uv_patch_dotnet.csproj `
  -c Release -r win-x86 --self-contained true `
  -o .\bin\Release\net8.0\win-x86\publish `
  -p:GrannyDllPath="<FULL_PATH_TO_GRANNY2_DLL>"
```

`GrannyDllPath` 是可选的构建期复制属性；省略则不复制 DLL，自行把合法兼容的 32 位
`granny2.dll` 放到 exe 同目录或 PATH。仓库和发布包都不携带该 DLL。

## 退出码

| 退出码 | 含义 |
|---|---|
| `0` | 写回并回读验证成功，同时写出 `<output>.patch.json` |
| `1` | 参数个数错误 |
| `2` | 不是 32 位进程；需以 `win-x86` 发布/运行 |
| `3` | 输入不存在、输出已存在、`params.json`/BIN 不符合契约、写回失败 |

## 验证状态

已有测试只覆盖源码级契约：无 DLL 构建、假 DLL 复制、参数/输入契约、纯函数校验。
真实 `granny2.dll` 读取、数据树写回、UV 回读和游戏内显示均为 **NOT_RUN**。
