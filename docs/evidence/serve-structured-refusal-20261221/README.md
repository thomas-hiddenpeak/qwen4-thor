# 主助手过程拒答与最终结构化回答

2026-12-21 · [#1095](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1095) · A07、A12、Q01 · L1 · [调用与恢复](../../SDK_METHOD_COMPATIBILITY.md#结构化回答与过程消息)

## 使用和回退

[独立包](readback.json) SHA-256 为 `7c60c6bdb3f8b470e147a78786d72f564e72dd8560ba4c08f0e0039a78f283b8`。
只更新 Python 和 Node 的 Responses 流读取器。原始资源保留拒答和后续文字，
校验通过的完整终态可以结束读取。结构化提取要另外判断有无可交付的答案。

主助手发出的 `commentary` 中出现拒答片段时，`response_structured_text` 返回 `None`，
`responseStructuredText` 返回 `null`。保留原始的 `output` 及已确认位置，
不要把后续数字作为查询凭据。单纯的进度说明和子助手的拒答不影响有效的主答案。
后续 JSON 仍须符合请求格式，不能用拒答跳过错误的 schema 或覆盖已收到的片段。

回退到[上一版](../serve-chat-raw-output-20261221/README.md) `cda5b83c0f4d0bd91799890b30cd165e4d5fb3c8ba36e0c666cf0be48b2be1e4` 时，
应用须先检查主助手所有阶段的拒答。项目示例仍随完整源码交付，继续使用[既有查询目录和记录](../serve-project-typed-20261220/README.md)。
rev794 的程序与随包读取器保持原状。

## 复现和验收

两端定向用例先在旧版复现，主助手拒答后仍交出 `{"n":7}`。修复后读取器 Python 28 项、Node 23 项，
项目资料查询 Python 53 项、Node 6 项通过。项目示例保留 `lookup_refused`，不能删除拒答再将查回结果改记成功。

[输入](cases.py)取自[原生程序查询](../serve-program-choice-20261216/http.json.gz)的 18 个流事件和同 ID 详情。
原版流保留发行号 792。其余受控样本修改消息阶段、归属、拒答和字段，未将反例当作实际模型回答。
复用 [Python](../serve-structured-dispatch-20261220/read.py) 与 [Node](../serve-structured-dispatch-20261220/read.mjs)
的进程内 SDK 传输，逐次核对方法、路径、beta 选择、原键和查回正文。
每个入口 150 组，普通和 beta 各 75 组，含 JSON、完整 SSE、数字游标、断线后同 ID 查询、原键 JSON 与流式查回。

| [新旧包对照](observations.json.gz) | 配对数 | 结论 |
|---|---:|---|
| 主助手过程拒答 | 600 | 旧版仍交出 JSON。新版保留终态，停止提取，含显式 root、空串、混合片段和 JSON 对象模式 |
| 原录制、进度文字、子助手拒答 | 360 | 两版都交付原始最终正文 |
| 最终拒答 | 120 | 均保留纯拒答，无答案 |
| 先前片段被替换或字段类型错误 | 180 | 均拒绝并保留可恢复位置。仅收到终态时无法核对先前片段 |
| 失败或未完成 | 240 | 均保留原状态，无答案 |

四版 Python SDK 的同步、异步和两版 Node SDK 共十个入口。配对数包含对照变体和调用方式。
无监听端口、模型启动、工具重做或设备切换。在对应提交根目录运行
`python3 -IB docs/evidence/serve-structured-refusal-20261221/verify.py` 可复核结果。
重新采集时在命令后依次提供工作目录与六版 SDK 的路径映射 JSON。
工作目录需有 `old.tar.gz`、`new.tar.gz` 以及对应的 `old`、`new` 解包目录。
结果另存到工作目录，历史记录保持不变。
