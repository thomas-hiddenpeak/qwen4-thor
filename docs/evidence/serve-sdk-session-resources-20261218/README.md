# 写入恢复的 SDK 专用方法

2026-12-18 · L1 · [起点 bce38fffb](base.txt) · [验证器](verify.py) · [合同结果](contracts.log)

[恢复矩阵](matrix.csv)逐字保留[前 2,297 行](../serve-chatkit-browser-retry-20261218/matrix.csv)，新增 447 行离线证据。两套 OpenAPI 中有 110 个写操作声明重试计数或幂等键。按六版 SDK 计算，共 660 个组合。

| [冻结索引](../serve-eval-client-contract-20261207/matrix.csv) | 组合数 | 证据口径 |
|---|---:|---|
| 公开资源方法 | 479 | 逐操作、逐版本均有至少一组专用方法记录 |
| 仅通用方法 | 133 | 保留通用调用记录 |
| 索引外操作 | 48 | 提示词 4 项、ChatKit 浏览器 2 项、翻译通话和追踪删除各 1 项，均按通用入口记录 |

这组统计只衡量方法与版本的覆盖。一次回放只证明记录中的行为。矩阵还区分来源、同步与异步、原生与替身后端、调用次数、结果及错误码。

## 断线后的会话和资源写入

[驱动](replay.py)调用 [Python](sdk.py) 的同步与异步方法以及 [Node](sdk.mjs) 的异步方法。对 26 个操作在内存模拟首次响应丢失，第二次返回 [Thor 保存的 409 响应](../serve-session-write-retry-20261218/README.md)及禁止重试头。197 组均只发送两次，计数为 0、1，最终错误为 stored_write_outcome_unknown。70 组的正文、目标和 Beta 与探针一致，127 组含不同正文或 Beta，分别标为 offline_sdk 和 offline_variant。

| 请求形式 | 组数 | [校验项](resources.json.gz) |
|---|---:|---|
| JSON | 105 | 正文、路径、计数、ChatKit 和旧版 Realtime 自动添加的 Beta |
| 空正文 | 65 | 删除和挂断不发送正文，保留两类客户端的 Content-Type 差异 |
| multipart | 18 | 分隔符可改变，逐字段及逐字节校验文件名、类型、内容和重复字段 |
| SDP | 9 | 通话创建保留原始协议正文及换行 |

[本机转发检查](gateways.py)选取 Node 7.47.0、Python 3.55.1 各 8 条已捕获的重试请求，在独立回环端口经原生入口和可选 nginx 到达 CPU 测试后端。[32 条记录](gateways.json.gz)中计数、正文哈希和 Content-Type 均保持，两个旧版 Realtime 方法附带的 assistants=v2 在两套入口都按路由移除。测试后端返回 409 和禁止重试头。仅使用合成文件字节，未产生真实媒体或外呼。

## 带键查回

[查回驱动](receipts.py)把[已存 Chat 和会话](../serve-stored-receipt-recovery-20261216/README.md)与 [Evals](../serve-eval-write-recovery-20261217/README.md) 的 25 条实机请求和回包用于七个专用方法。两类 SDK 禁用自动重试，均只发一次。核对原键、目标、JSON、计数 0 及 q4t_replay_only 为布尔值真。Python 通过 [extra_body](lookup.py) 传入扩展字段，Node 在[请求对象](lookup.mjs)中传入。离线使用 JavaScript 运行时，上游 TypeScript 对扩展字段的支持另行判断。

[250 次查回](lookups.json.gz)中，160 次按回包核对对象标识、适用的元数据、运行状态和分页项 ID。另 50 次结果未知，20 次键冲突，20 次结果不可用。保留原失败语义。不要移除查回标志后重发写入。查回能力以目标部署声明、原键和记录保留期为准。

本轮未启动模型或更新设备。rev794 用户继续使用单次写入助手关闭自动重试和跳转。新保护随下一次综合发行核对。完整应用接口、客户端流式与故障组合继续按[总计划](../../SERVE_MASTER_PLAN_2026-11-08.md)推进。

~~~bash
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/stored_write_matrix.py --access resource \
  --sdk python-3.55.1 --path /v1/realtime/calls
~~~
