# 在 GET 方法下核对写入失联后的读取

[#1226](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1226) · [SDK 索引](sdk.csv) · [恢复明细](matrix.csv) · [Responses 错误](errors.csv) · [操作步骤](../../SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)

## 可以得出什么结论

| 第一次请求的确认丢失 | 显式再查一次 | 能采用的读取结果 | 回包无效 | 状态未知或读取断线 |
|---|---|---|---:|---:|
| 批次、Evals、Threads 或向量文件批次取消 | 860 次，查同一任务 | 已取消 60 次，未结束 40 次，其他终态 70 次 | 450 | 240 |
| Responses beta 删除 | 150 次，按原选择器查原 ID | 仍可见 20 次，排队和处理中各 10 次 | 40 | 70 |
| 向量搜索 | 410 次，查同一向量库 | 90 次读到活动和过期信息 | 250 | 70 |

每次只记录实际发出的 GET。回包无效包括内容矛盾和 HTTP 202、206 等不满足合同的结果。
状态未知包括跳转、HTTP 错误或第二次通信失败。读取成功也无法证明是哪次操作造成的，
例如查到 404 仍不能断定删除成功。不要据此重发原请求。

## 覆盖与来源

四版 Python 同步和异步、两版 Node 各执行 142 组。原来的[取消核对](../serve-cancellation-readback-20261220/checks.csv)
与[可见性及活动核对](../serve-read-after-loss-20261220/checks.csv)按原写操作提供汇总。
本次用当前源码和相同 SDK 在内存中复查[取消](serve-cancellation-readback-20261220.json.gz)
与[删除及搜索](serve-read-after-loss-20261220.json.gz)，逐项与原始读取记录一致。
取消与搜索通过 SDK 通用 GET。beta 删除后查回使用对应资源方法，旧版走普通资源并显式传查询参数。
三个多代理用例保留原头，每个入口各跑一次。另行采集的 Node 分页不计入。

[旧明细](../serve-beta-recorded-terminals-20261222/matrix.csv)的 7,730 条原样保留。
追加的 1,420 条标记为 `offline_variant`。原始 POST 或 DELETE、本轮复核与历史复核不会重复计入。
36 个 SDK 与 GET 目标组合受影响，其中 30 个此前查不到恢复观测。
84 行 Responses 错误索引覆盖 4,000 条观测，新增的 150 条仅关联 beta GET。
4xx 和 5xx 的 `unknown` 表示无法确认操作结果，须与已留存的服务器错误分开看。
先前 [120 条首次发送建议](../serve-compute-selectors-20261221/guide.csv)保持原样。

## 复核与回退

在本提交执行 `python3 -IB docs/evidence/serve-loss-read-index-20261222/verify.py`。
[校验脚本](verify.py)从历史场景重建[预期表](plan.json.gz)，比较原始记录、路由、请求顺序、
状态分类和各 SDK 计数，重新生成三份索引。[114 项测试](tests.txt)含漏发、重复、改写路径、头、重试及资源错配。
[复查脚本](replay.py)的三个参数为源码根目录、六版 SDK 路径 JSON 和已有的空输出目录。
Python 项填解释器路径，Node 项填 SDK 包目录。仅测试内存传输，未启动服务或修改设备。

回退至 [`f3b7ed9db`](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/f3b7ed9db3d19472b7433dbdc5c1ad8f3c9d13be) 时，
先按单次发送指南中的原写入找上述两张核对表，再用 `get_target` 和 SDK 版本查当前状态的证据。
