# 工具续答查回和每个输入页使用同一项目

[A07、A08、A12、Q01 · #1347](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1347)
· [两种入口](../../SDK_METHOD_COMPATIBILITY.md#从续答输入页确认实际回填)
· [清单](readback.json) · [变更回执](change-validation.json)

## 使用条件

应用已收到工具续答 ID 时按 ID 读取，尚无 ID 时走原键只查。
完整回复及四页实际输入都须从原项目核对。静态密钥、服务地址、项目和组织需与原写入匹配。
不要在核对过程中更换底层连接、凭据来源、代理和事件钩子。
检测到共享 HTTP 默认头变化、断线或缺页时，不交付当前回答。恢复原项目后从头只读核对。

[原版](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/7e6de301736cebab338f27d1e68c889cc52c2834)
复制了静态密钥与地址，但 SDK 副本仍可能引用共享默认头，或在构造后续请求时重新读环境。
[当前源码](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/77da86e288e4b996cf78af412abf0b347ed6c40a)
为首个响应和后续各页复制原 SDK 默认头，不改写应用客户端。
仍要求原静态身份。未检测任意传输代码、后端别名或外部凭据自身的变化。

## 定向核对

使用[项目审批与文档查询的原记录](../serve-tool-key-inputs-20261222/README.md)，
普通和 beta、原键和 ID、四版 Python 同步及异步、两版 Node 各九个场景。
对照首次请求之前、收到响应之后和翻页途中的变化。
检查各自适用的 SDK 默认头、多值字段、Headers 对象、环境及共享连接默认头。
每次核对请求方法、服务地址、路径前缀、选择器、原键、只查请求体、身份、分页顺序和断线位置。

| 同样的 360 组 | 变更后仍带新配置继续读取 | 原配置完成 | 共享传输变化停止 | 途中断线 |
|---|---:|---:|---:|---:|
| [原版](before.json.gz) | 220 | 100 | 0 | 40 |
| [当前](after.json.gz) | 0 | 256 | 64 | 40 |

原版与当前都是 180 个只查 POST，GET 从 1,580 降为 1,388，减少的 192 个均在共享传输变化后停止。
[Python](client.py)和 [Node](client.mjs)只在本地内存传输中切换合成配置。
没有连接真实账户、写入服务、执行工具或启动模型。229 项相关单元通过。
[两版文档对照](../serve-followup-structured-20261222/README.md)复跑 1,500 组，结论和请求记录均未改变。

## 交付与回退

[工具续答独立包](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包) `q4t-responses-tool-followup.tar.gz`
的 SHA-256 为 `37c1b5ab3238d0cad13390297eebf16fc2b7cff2f85527875fbe6d88aee36292`。
仅两份 `tool_input_recovery` 实现和 Node `write_client` 变化。
解包后复跑 360 组和此前按原键 1,140 组、按 ID 620 组，均与相应记录一致。
保留[前版](../serve-upload-client-snapshot-20261222/README.md) `a4ea2735d26e`，
用 `--tool-followup --source-commit 7e6de301736cebab338f27d1e68c889cc52c2834` 选择其交付记录。
回退时整个操作独用隔离的客户端和环境。八文件包和设备登记不变。

仓库根目录运行 `python3 -IB docs/evidence/serve-followup-project-20261222/verify.py` 离线复核。
在项目独占租约内给 [verify.py](verify.py) 追加六版 SDK 路径表，复跑源码和业务对照。
同一租约内给 [package.py](package.py) 依次传入当前归档和 SDK 路径表，核对隔离目录。
