# 程序子调用的视频回填

2026-12-20，Thor，[#918](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/918)。
基线 `8e0c8c237ae0c4bfef220e368fd0fdecb2a7d00b`。在对应提交执行
`python3 -IB docs/evidence/serve-program-child-video-20261220/verify.py` 离线检查[验收清单](change-validation.json)。
[应用接入](../../APPLICATION_SERVICE.md#程序读取工具返回的视频) · [原生测试](../../../tests/server_responses_program_execution_test.cpp)。

## 现象与原因

1. 已存程序发出一次函数调用，客户提交 TXT、VP9 WebM 和尾部文字。
   生成和计数先接受公开文件，展开为帧后再套用公开枚举，错误拒绝 `input[0].output[1]`。
   [早期失败](../serve-program-input-20261220/README.md)和[本次原始回执](host.json.gz)均保留。
2. 仅对服务准备完成的程序子调用结果，按内部视频合同检查帧。其余字段继续走公开格式检查。
   用来核对公开结构的副本移除已验证的内部帧。工作进程收到的结果仍含完整帧。
3. 后续调用身份依赖先前结果的实际内容。重开时，按条目、路径与原内容绑定读出已保存的快照，
   在检查子调用之前还原程序所见结果。此步强制冻结读取，不补取网络源。正常文件处理仍负责请求总预算。

## 本机组合与限制

[修复前](first-link.json)十项中两项失败，计数和两次生成准备都被拒。[修复后](units-link.json)增加反例，十项通过。
[程序](native.json)与[前版](../serve-program-input-20261220/program-result/native.json)逐项对照，
1,157 个生产输入中五个发生变化。程序、存储、文件和类型校验使用原生进程，模型增量由夹具提供。

- 程序看到文档关键字、六帧、末帧 2.5 秒和尾部文字，唯一结果为 `true/6/2.5/end`。
  向公开生成或计数提交同一组内部帧仍拒绝。未知类型和坏 Base64 返回 400，限一份文件时返回 413。
- 同一父程序收到不同结果后再次调用相同函数和参数。两条分支的后续调用 ID 不同。
  重开后交叉回填被拒。使用原 ID 通过冻结和恢复，单条终态为 `6/left/21`。
- 独立的[无存储对照](stateless.json.gz)在第三次完整重交时报告调用身份变化。
  [#920](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/920)单独处理没有快照的原始内联历史。
  此失败未计入上述十项。没有使用 HTTP、GPU 或外部账户。
- 交付主线源码，设备 rev794 不变。回退用基线重编。旧程序会再次拒绝该视频组合，请保留原记录。

## 跨消息附件与受理边界

[#921 的首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/921#pullrequestreview-6425681909)
后，在同一组用例里扩大了组合。[两次原始失败与复验](mixed/host.json.gz)包含测试源、驱动和进程输出。

| 输入变化 | 原先观察 | 修复后 |
|---|---|---|
| 先给用户消息加一份 TXT，再给工具结果加 TXT 和视频 | 打开单条结果时误读其他消息的绑定，返回 503 | 筛选当前条目，重开后错分支拒绝，原分支冻结和恢复后仍得 `6/left/21` |
| 来源总预算缩到 256 字节 | 生成和计数都给出内部路径 `/output/1` | 均返回 413，指向 `previous_response_id` |
| TXT 换为 2 MiB 的反斜杠并保留视频 | 准备、计数、冻结均为 200，恢复为 400 | 文件展开后按完整程序历史检查 8 MiB，准备和计数均返回 400，未进入可执行状态 |

[首轮](mixed/first-link.json)九项通过，[加入另外两个条件](mixed/second-link.json)八项通过。
[修复后的生产对象](mixed/native.json)和[最终链接](mixed/units-link.json)覆盖十项，全部通过。
展开上限用例只覆盖不需要模型摘要的文件。未新增模型、外网或设备发行验证。

## 程序结束后继续普通对话

[#921 复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/921#pullrequestreview-6425698418)
后，同样的 TXT 作为已结束程序之后的普通用户附件，复现额外 400。单条旧结果超过
文件数上限时，另有一处 413 缺少公开字段。[原始输出](limit/host.json.gz)
和[初次链接](limit/first-link.json)保留这两项失败。现在只在程序仍待恢复时约束
展开历史。另查文件数量和渲染字节两种无片段下标的错误，均指向前序响应。
[本次程序](limit/native.json)的[十项回归](limit/units-link.json)全过。
