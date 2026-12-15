# Responses 推理、摘要与引用核验

2026-12-15，A01、A07、A11、A12、Q01、Q02 的客户端 L1。只用历史业务记录和本机 SDK 模拟传输。旧版在调用方已提供请求的情况下仍接受被改写的推理和引用。复现使用异常副本，六份原始完成记录没有出现这些错误。

## 结果

每版 SDK 的对照结果如下。Python 使用 2.8.1、2.33.0、3.42.1、3.55.1，Node 使用 6.34.0、7.47.0。

| 输入和观测 | 正常保留 | rev786 误收 | 修复前主线误收 | 源码拒绝 |
|---|---:|---:|---:|---:|
| [正文、摘要、加密值和游标](replay.json) | 15 | 34 | 34 | 34 |
| [检索文件、网址和容器文件引用](citations.json) | 15 | 42 | 42 | 42 |
| [JSON 读回和字段选择](resources.json) | 7 | 17 | 17 | 17 |

[工具调用](../serve-responses-summary-business-20261109/business-02/tool.wire)的流共 127 帧。将第 6 号推理片段改写后，旧版仍交出终态并将游标推进到 126。修复后保留在 1，可从第一个输出项重读。在原游标 4 后只收到几帧再转同 ID 查询，错误片段也会被识别，游标保持 4。还有[自动压缩](../serve-compaction-business-20261109/automatic.wire)和[审核](../serve-moderation-business-20261110/combined.wire)的正常对照。

[文件检索](../serve-file-search-business-20261112/hidden.wire)、[网页检索](../serve-web-search-business-20261117/records.tar.gz)和[容器文件导出](../serve-program-file-citation-20261213/http.json.gz)均保留原回答。文件或网址变化、引用缺失、次序和下标错误均有反例。容器记录只有响应，回放时提供原流式开关和输出选择。引用的权限、可信度与实际内容由应用负责。加密值只做可见性及一致性核对。

[Python 97 项](python.txt)和 [Node 92 项](node.txt)均通过，含中文与补充平面字符、异步读回、多引用和重复读取。[9 帧截断诊断](diagnostics.json)保留原有未完成状态。最终读取器的 [MCP 审批与工具选择结果](policy.json)连同游标和[上一组](../serve-response-mcp-policy-20261215/current.json)一致。

## 使用与复核

调用方法见[读取器说明](../../../tools/serve_responses/README.md#visible-answers-and-resumable-streams)。复用创建时的请求选项。续读只核对实际收到的区间。要求全量核对时从头重放。rev786 两包仍需使用源码读取器才能获得这些检查，下次综合发行与 MCP 一起验证。没有修改设备、启动模型或对外发起请求。

在仓库根目录执行 `python3 -IB docs/evidence/serve-response-terminal-20261215/verify.py` 核对三组输入、六版 SDK 的结果和游标。[回放脚本](replay.py)、[引用脚本](citations.py)和 [JSON 脚本](resources.py)都接受 SDK 路径清单、读取器目录和新结果文件三个参数。[截断诊断](diagnostics.py)使用源码读取器。
