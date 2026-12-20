# Responses 恢复流在 HTTP 正文正常结束后确认终态

[#1075](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1075) · A07、A12、Q01 · L1 · [用法与回退](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)

[独立包](readback.json) `be5caf651fbad94edde581e7c81787c4563fb010781b398aaec6f97051117ff1`
与[回退包](../serve-chat-media-fields-20261220/README.md) `19e0e43e0e41ff60b5289bf4c149977cbfc1b95240a786ce4d7c807f36c3b59e`
各八个文件。仅更换 Python、Node 的 Responses 读取器。回退或仍用 rev794 随包版本时，
应用要在执行工具或交付答案前另核对原始流尾和 HTTP 正文结束。两轮项目查询还需同提交的应用源码。

## 原始问题和处理

SDK 遇到 `[DONE]` 可能提前退出或丢弃后续事件，即使后续是错误。按 ID 续读时，旧版可能把游标推进到第 9 号终态。
保留原始字节检查入口，在交给 SDK 之前消费这个可选标记，继续逐条检查到传输结束。
普通终态不要求附加标记。允许一次无名称或 `message` 的标记以及心跳和控制行。新数据、重复标记、
残缺事件和读取错误都会阻止确认。终态前的正常进度仍可以提交。本组续读错误时仅确认到第 1 号事件。

按需读取，保留单事件 96 MiB 上限。调用方应设置业务期限，持续心跳可能使空闲超时一直不触发。
只传已解码对象的自定义迭代器无法补查传输。分块与压缩完整性仍由 HTTP 层负责。
未改动模型、服务执行、持久格式、设备登记或用户目录。没有发起真实 HTTP 或模型请求。

## 回放结果

[逐例记录](observed.json.gz)复用[原生报文与游标](../serve-sse-wire-20261220/README.md)，在其后构造额外事件和传输故障。
普通及 beta 的按键查回、按 ID 续读分别覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步及异步入口，
Node 6.34.0 和 7.47.0。逐项核对请求方法、查询参数、操作键、正文、结果、游标及传输关闭方式。每例只发一个模拟请求。

| 对照 | 新包 | 其中旧包误收 |
|---|---:|---:|
| 原生流、单个结束标记、心跳、注释 | 160 个通过 | 0 |
| 迟到错误、重复终态或标记、残缺及无效事件、过早的标记 | 280 个协议错误 | 232 |
| 标记后传输中断 | 40 个传输错误 | 36 |

另[复跑前一套 1160 个对照](verify.py)，结果及游标均不变，其中 28 个合法标记从提前关闭变为读至末尾。
两套执行都使用内存传输，解出的两个包逐件核对。开发目录修复前后的观测与两包逐例相同。

[Python 项目查询](project.py)用[存档的两轮 JSON](../serve-project-receipt-recovery-20261217/observation.json.gz)
与[登记原件](../serve-storage-guard-release-20261216/issued.json)重建结构化问题和事件。
[32 组新旧对照](project.json)中，正常 16 组均直接交付 792。另 16 组旧包在标记后有错误时仍确认，
新包报告 `lookup_invalid`，不写最终证明。显式接续时只按原 ID 做一次 GET，再次打开无需联网。
本机临时目录中的结果原件不变，实际资料只读一次。[两版 Node 共四组](node.json)
经[共享存储入口](../../../tools/examples/js/test_response_project_receipt.mjs)检查同一故障与接续行为。
这些记录只证明客户端结算，未复测[已发行服务的实机查询](../serve-project-typed-20261220/README.md)。

## 独立评审补验

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1076#pullrequestreview-6431535480)还指出 Node SDK 可以把
`AbortError` 转为迭代结束。[首版候选](first-review.json)在此路径仍有漏检。
[48 组成对记录](abort.json.gz)包含普通和 beta 的查回及续读，分别在终态前、终态后和可选标记后
注入取消，另有相同位置的自然结束。两个 Node 版本各 8 组收到终态后被中止却仍确认成功，
另各 4 组在终态前取消时误报协议错误。修复后 24 次均保留 `AbortError`，续读未提交终态。
自然结束的 16 个正常终态及 8 个缺失终态判定不变。取消样本模拟 Fetch 正文中止，不是真实设备断网。

在 SDK 迭代结束把控制权交给终态核验之前，先检查调用方取消、底层读取异常和实际 EOF。
另用[单元](../../../tools/serve_responses/test_stream_client.mjs)核对调用方取消原因及 SDK 未读正文就正常返回。
首版至最终包仅变化 Node 的 Responses 读取器，重放受影响的 96 组标记检查和 232 组既有对照结果完全一致。

## 复核

仓库根目录运行 `python3 -IB docs/evidence/serve-response-stream-end-20261221/verify.py` 核对存档。
按[独立包说明](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)验包并把新旧包分别解到新工作目录下的
`new` 和 `old`。六版映射文件以 `python-版本` 和 `node-版本` 为键，分别指向 Python 可执行文件和 Node 的 openai 包目录。

```bash
d=docs/evidence/serve-response-stream-end-20261221
python3 -IB "$d/verify.py" "$sdk" "$work"
python3 -IB "$d/abort.py" "$work" "$sdk" "$work/new"
TMPDIR="$work" "$python" -IB "$d/project.py" "$work"
Q4T_LOOKUP_SDK_DIR="$pkg" Q4T_LOOKUP_SDK_VERSION="$version" \
  node --test --test-name-pattern='structured answer with a late error' \
  tools/examples/js/test_response_project_receipt.mjs
```

第一条命令在工作目录新建 `paired.json.gz`。[取消检查](abort.py)使用工作目录中的临时传输脚本。后两条分别对各 Python 和 Node 版本执行。
安装和复核 SDK 时应重新确认原始流检查仍发生在 SDK 解析之前。
