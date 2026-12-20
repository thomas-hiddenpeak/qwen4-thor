# 在 Node 中读回保留的用户消息与工具回合

[#975](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/975) · L1 · [使用示例](../../SERVE_ACCESS.md#node-读取压缩窗口) · [取包和核验](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)

[八文件独立包](readback.json) `4dd3b90b4decf7ea94c50fe14e22abbf985c2ae554a866a699cbba52efc5b0a8`
更新 Node 模块与类型声明，其余六个文件不变。回退至
[`23f93f8babc84a01eb4c8d4c33468842decc14a839c99f78069dda9c6bbbba0b`](../serve-sse-wire-20261220/README.md)
时保留原上下文，旧模块没有 `readCompactWindow`。设备 rev794 未换包。含自定义工具的公开历史
需使用 [#976 的服务](../serve-compact-retained-20261220/README.md)，不要自行补写状态。

## 类型和发送结果

Node 24.18.0、TypeScript 5.9.3。两版官方 SDK 的
[原始类型](initial.mts)只把消息视作助手回复，比较用户角色报 TS2367。7.47.0 另报 TS2339。
[配套声明的示例](client.mts)以严格模式编译并运行，逐项取回用户 ID，区分工具入参与结果。

| SDK | 核对原样续接 | 窗口拒绝 | 额外响应故障 | 其中使用 #976 的续接 |
|---|---:|---:|---:|---:|
| 6.34.0 | 51 | 172 | 36 | 5 |
| 7.47.0 | 51 | 172 | 36 | 5 |

[输入](cases.py)每版取两条[既有 SDK 记录](../serve-sdk-routes-20261126/compact-six-sdk-wire-20261130.json)、
[工具对照](../serve-compact-tools-20261220/README.md)及派生窗口，另取五组未改动的 #976 实机窗口与后续正文。
派生标记只核对封装格式。带显式内部状态的历史仅供兼容检查。仅服务能确认标记有效性、
恢复未公开的状态并核定客户。对待定调用不做自动执行决定。

[传输替身](probe.mjs)在内存里接收官方 SDK 实际序列化的正文。五组记录按原后缀追加输入并核对既有回答，
其余续接只用占位回包。标准与 beta 各检查一次成功示例和 18 项拒绝，包括分段、长度、
媒体类型、重复字段、编码、截断、空窗口、标记、用量、数字精度、图像策略、角色、孤立结果及 400、401、429、502。
异常示例使用静态 API Key，每例只向替身发送一次。认证刷新需另行控制。
本轮没有网络、GPU 请求或新增真实续答。

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/978#pullrequestreview-6427974180)后的
[原失败记录](first-review.tap)来自提交 `5011dd474` 加入两组新测试。19 组历史和策略对照中有 12 组行为不符，
另有 5 个数字原文在解析中失真却未被拒绝。修复后两组均通过，保留等价十进制写法与未完成搜索的正例。

## 复核

仓库根目录运行 `python3 -IB docs/evidence/serve-node-compact-tools-20261220/verify.py`。
核对八文件身份、[原始观测](observations.json.gz)、示例、每组路由、发送次数、正文与窗口摘要。
如需重新采集，在独立开发目录中给每版分别准备 `node_modules/openai`，
将两个 `.mts` 示例及包内 Node 读取器与声明放到该目录。分别编译原始和新示例，
保留前者的类型错误。在仓库根目录设置 `dest` 为该目录，`v` 为 SDK 版本后执行以下命令。

```bash
d=docs/evidence/serve-node-compact-tools-20261220
tsc --strict --skipLibCheck --module nodenext --target es2022 "$dest/client.mts"
python3 -IB "$d/cases.py" "node-$v" > "$dest/cases.json"
node "$d/probe.mjs" "$dest/node_modules/openai" "$dest/stream_client.mjs" \
  "$dest/cases.json" "$dest/client.mjs" > "$dest/sdk.json"
```
