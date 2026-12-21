# Responses 输入页的已处理 ID

[主单 #1203](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1203) · [用法](../../SDK_METHOD_COMPATIBILITY.md#responses-输入项分页与重取) · [源码摘要](helpers.json) · [验证记录](change-validation.json)

L1。仅用同一提交的完整源码，不切换独立客户端或设备。此功能显式启用。

## 使用条件

应用按原响应、身份和读取条件保存一个有序的已处理 ID 列表。
以默认降序读取时按收到的顺序保存，不要按 ID 排序。显式传非空游标时必须与列表末项相同。
只传 `after` 的旧用法仍只检查当前游标。空页不追加 ID。不要把未确认的页写入进度。
若进度损坏或请求失败，先对照原记录。历史条目只供核对，不能授权工具执行。

## 对照

[驱动](verify.py)从[发行记录查询](../serve-responses-sdk-business-20261128/requests.json)重建普通和 beta 两页消息，
加上[原生工具记录](../serve-history-selectors-20261221/native.json.gz)。合成分页、较早 ID 重现、查询内容变化及连接丢失都是离线夹具。
复用[原探针](../serve-input-item-recovery-20261220/README.md)的内存传输。四版 Python 同步及异步和两版 Node，按适用的密钥及工作负载身份共 18 种。
逐次核对路径、顺序、页长、选择项、游标、beta 参数、多代理头和零重试。两种顺序、两种路径和多代理开关独立组合。

| 两版结果 | 观测 |
|---|---|
| [仅传游标](before.json.gz) | 1,296 次读取中有 432 次误收更早页的工具、消息或同 ID 改写的工具 |
| [传完整进度](after.json.gz) | 相同 432 次拒绝整页。另有 576 次错误进度在发送前拒绝。没有传递本地列表或追加请求 |
| 两轮各自的其余对照 | 144 次丢失只记失败，按相同参数显式再取成功。720 次正常返回含 144 次仅传游标仍会交出早期重复项的旧用法对照 |

两个 Node SDK 版本均通过[新增用法](types.mts)和[原有调用](../serve-input-item-recovery-20261220/types.mts)的 TypeScript 检查。容量与等待期间进度变化另有两端单测。
首审发现带 `-1` 属性的空数组可丢失显式游标，新反例在首审版失败。当前助手仅从有效成员取得最后一个 ID，空列表与非空游标冲突时发送零次。
按同一入口复验[原会话分页](../serve-conversation-pages-20261220/README.md)的 306 项结果不变。
本轮没有模型、真实服务或设备操作，未证明跨请求快照、替换为新 ID 的内容等价或业务恰好处理一次。
方法和 HTTP 路径不变。SDK 方法表继续保留原输入页的 504 次观测，以上新助手对照单独计数。

执行 `python3 -IB docs/evidence/serve-response-input-progress-20261221/verify.py` 核对记录。
加 `--sdk` 指向驱动所列六版环境的 JSON 路径表可重新执行当前助手，Python 条目为解释器，Node 条目为包目录。
加 `--before` 指向上版 `tools/serve_responses` 复现旧结果。回退后用原游标续读，应用需自行核对全部已处理 ID。
