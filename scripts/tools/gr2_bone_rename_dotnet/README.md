# gr2_bone_rename_dotnet

改 GR2 里的 **skeleton / bone / model 名字**。只改名字，不动层级、变换、权重、顶点和动画数据。

## 来源

泛化自私有 campaign 工具链里的 `gr2_bone_rename`：原工具把 `Bip01_*` 写死改成 `Pikeman_*`。这里保留该预设，并增加任意映射。

## 依赖

- 32 位进程（`win-x86`）
- 合法自备的 32 位 Granny 2.x 运行时（`granny2.dll`），放 exe 同目录或 PATH；仓库和发布包都不携带该 DLL
- 在 Granny 2.11.x 上验证过；其他 2.x 版本需自行验证

## 构建

```powershell
dotnet publish .\gr2_bone_rename_dotnet.csproj `
  -c Release -r win-x86 --self-contained true `
  -o .\bin\Release\net8.0\win-x86\publish `
  -p:GrannyDllPath="<FULL_PATH_TO_GRANNY2_DLL>"
```

`GrannyDllPath` 是可选的构建期复制属性：省略则不复制 DLL，自行把 DLL 放到 exe 同目录或 PATH。

## 用法

```text
gr2_bone_rename_dotnet <in.gr2> <out.gr2> [选项]
```

| 选项 | 说明 |
|---|---|
| `--map "old=new,old2=new2"` | 精确名映射，优先于预设 |
| `--preset pikeman` | `Bip01` → `Pikeman`，`Bip01_*` → `Pikeman_*` |
| `--preset bip01space` | `Bip01_*` 里的下划线换成空格 |
| `--tag <int>` | 覆盖输出 GR2 tag；默认从输入文件头 `0x44` 读取 |
| `--probe` | 只打印会改哪些名字，不写文件 |

示例：

```powershell
gr2_bone_rename_dotnet in.gr2 out.gr2 --map "Bip01_Head=Head,Bip01_Neck=Neck"
gr2_bone_rename_dotnet in.gr2 out.gr2 --preset pikeman
```

至少要给 `--map` 或 `--preset`；否则工具拒绝执行（避免误重写文件）。
输出文件已存在时同样直接拒绝，不会覆盖；`--probe` 不写文件，因此不检查输出是否存在。

## 错误与退出码

| 退出码 | 含义 |
|---|---|
| `1` | 参数错误：缺 `--map/--preset`、映射格式错误、未知预设/参数、`--tag` 不是无符号整数 |
| `2` | 不是 32 位进程；需以 `win-x86` 发布/运行 |
| `3` | 输入不存在、输出已存在、GR2 头过短、读取/写出失败 |
| `4` | 写回初始化失败 |

错误信息写到 stderr，正常结果仍走 stdout。

## 输出

- 输出是**未压缩 GR2**（platform magic `7AF2125C`），不是仓库导出链的 `29DE6CC0`
- 骨架名、骨骼名、model 名会改；mesh 名和材质名不动

## 重要限制

**不会改动画轨道名。** 如果输入文件带有 animation/track group，改名后轨道名和骨名
不再匹配，游戏里动画会绑不上或保持 rest pose。

所以：

- 只对**纯模型 GR2** 使用
- 带动画的文件，要么先拆动画（`granny_anim_split_dotnet`），要么改名后另行处理轨道名
- 部署前用 `granny_anim_binding_dotnet` 验证轨道是否还能绑定

## 验证记录（私有环境，公开包不可复现）

`artifacts/korean_paddy/korean_paddy.gr2`：

```powershell
gr2_bone_rename_dotnet.exe korean_paddy.gr2 renamed.gr2 --map "bone_master=renamed_master"
```

输出读回：

- skeleton：`renamed_master`
- bones：`renamed_master`, `paddy `
- model：`renamed_master`

`--probe` 确认不写文件。
