# Responses 恢复时固定多代理选择

2026-12-21 · [#1115](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1115) · A07、A08、A12、Q01 · L1 · [使用说明](../../SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)

## 影响与回退

[HTTP 接入](../../../src/server/chat_http.cpp)单独读取多代理头，[按键查回](../../../src/server/responses_api.cpp)据此选择目标。
原客户端显式关闭多代理时，预设的 `OpenAI-Beta` 仍可能启用它。
使用无此默认头的 SDK 和 HTTP 客户端，按原记录分别指定 beta 查询和多代理头。
助手发现默认选择时拒绝发送。Node 将一次性默认头迭代器视为不可验证，保留原迭代器。
自定义传输或反向代理仍须保证不添加或改写选择器。

[八文件包](readback.json) SHA-256 为 `61c6c2c05cb5acc79018163c4736f34f3791eb98471e94701919d63b02ee5d97`，包含按键查回、读取、续流与后台取消。
单次写入与输入分页另取[同提交源码](helpers.json)。[取包和核验](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)。
退回 [`8f95429f921c`](../serve-vector-search-direct-20261221/README.md) 和 `99a013541` 的助手时，
除删除助手已有检查外，其他入口务必手工排除默认头。保留原操作键、身份、游标，不能补写未知操作。

## 定向验证

[六版 SDK 表](../serve-conversation-pages-20261220/sdk.csv)按方法、完整路径和版本定位 84 个 Responses 组合，
对应[原始恢复表](../serve-conversation-pages-20261220/matrix.csv)1,168 条观测，其中 beta 612 条。
仅单次发送的 30 个组合与[现有指引](../serve-vector-search-direct-20261221/guide.csv)一致。
普通删除的标记重试记录与 beta 删除的断线记录分别保留。没有新增服务端回执。

[Python 同步和异步](probe.py)及 [Node](probe.mjs)用实装 SDK 和内存传输，对照[旧版](before.json.gz)与[候选](after.json.gz)。
普通与 beta 各核对创建、JSON 和流式查回、按 ID 读取、从事件 0 续读、取消、输入项分页、删除、压缩和输入计数。
使用受控 404 观察发出的首个请求，核对路径、查询、请求头、查回标记和重试次数。压缩和输入计数助手无多代理开关。

| 原版行为 | 配对数 | 新版行为 |
|---|---:|---|
| 未预设选择头，保留无关的 `X-Project` | 360 | 逐项一致 |
| 删除助手已预先拒绝 | 96 | 继续拒绝 |
| 未选多代理却带上默认头 | 414 | 发出前拒绝 |
| 显式选择与预设叠加为两份头 | 48 | 发出前拒绝 |
| 明确预设但未见上述冲突，含 Node 6.34.0 忽略 Map 的情形 | 306 | 按统一规则拒绝 |

共 1,224 对。使用两版解包的读取器和各自源码助手复核结果相同。另有 76 项 Python、140 项 Node 检查通过。
[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1116#pullrequestreview-6433116538)后补测主机和网关前缀与资源同名。
六版 SDK 在两类地址下都能按原选择发送一次 `POST /threads`，保留 `assistants=v2`。
本次只核对客户端和协议。未向真实服务发送请求或启动模型，设备 rev794 保持原样。

[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1116#pullrequestreview-6433091662)后，
补充[84 对边界观测](edges.json)。`initial` 使用受审提交 `b40a03232`，其中 76 次意外携带默认头。
[Python](edge.py)额外检查标准库 Message 映射和异步凭据解析时改变默认头。
[Node](edge.mjs)覆盖带自有属性的 Map 和异步发送前修改共享 Headers。两端都核对路径规范化。
修复后 68 次发出前拒绝，16 次异步调用按原选择发出。记录中的空数组代表未发出，嵌套空数组代表一次请求且不含选择头。

在本提交根目录执行以下命令。SDK 映射是以版本标识为键、Python 解释器或 Node 包绝对目录为值的本机 JSON。
`OLD` 指向旧版 `tools/serve_responses` 目录，需包括读取器、写入助手和 Python 压缩助手。

```bash
d=docs/evidence/serve-response-selector-headers-20261221
python3 -IB "$d/verify.py"
python3 -IB "$d/verify.py" --sdk "$SDK_PATHS" --prior "$OLD"
```
