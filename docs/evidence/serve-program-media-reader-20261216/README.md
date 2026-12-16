# 程序化工具媒体结果的客户端检查

2026-12-16，A07、A10、A11、A12、Q01、Q02 的独立客户端 L1 交付。
[八文件包](readback.json) SHA-256 为 `02739f1069ee6dbf28260a0eab26fa5a692326f69ee5350ab61746889f72fc3a`。
按[核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)从项目仓库生成和检查。
只有 Python 和 Node 的 Responses 读取器发生变化。Chat、类型声明及持久任务运行文件与
[上一版](../serve-response-format-identity-20261216/README.md)相同。回到上一版会失去本次媒体检查。

## 检查边界

读取器比较开始事件、结束事件与最终资源时，也核对 `program_output.result` 中完整的
`q4t_program_content_v1` 标识和换行。普通文本维持原样，嵌在正文中的标识不会触发解析。
带标识的已发布内容必须是最多 256 项的数组。检查重复键、未知内容、文字类型、图片详细程度和规范 Base64。
图片须有匹配的 PNG、JPEG 或 GIF 签名。视频帧须有 PNG 头尾标识，
2 至 16 帧对应同样数量的时间戳，在 0 到 86400 秒之间严格递增。
拒绝将未解析文件 ID 或网络 URL 当作已冻结的输出。没有自动下载或执行。

[原生文件处理](../../../src/server/file_expansion.cpp)负责在发布前解析源文件，
[媒体准入](../../../src/server/media_admission.cpp)和[视频转换](../../../src/server/file_video.cpp)负责服务端检查。
客户端不解压图片、不验证全部像素或来源真实性，也无法发现整体替换成另一组结构合法的画面。
原件授权及可信存储仍由服务和应用负责。rev792 仍未提供新程序的 `file` 函数。
部署[原生文件能力](../serve-program-inline-files-20261216/README.md)需保留 v1、v2 执行记录的接续条件。

## 离线证据

复用[真实工具调用的 7 帧视频和 19 个 SSE 事件](../serve-program-inline-files-20261216/http.json.gz)，没有启动模型或请求设备。
[变体生成器](cases_media.py)同时更改开始项、结束项、最终资源与同 ID 查回结果，保留调用身份与回答。
六种 SDK 对已存记录、完整流、终态续读和缺终态查回各执行 5 个有效对照及 21 个反例。

| 结果 | 有效读取通过 | 异常读取通过 | 异常读取拒绝 |
|---|---:|---:|---:|
| 上一版 | 120 | 504 | 0 |
| 当前版 | 120 | 0 | 504 |

追加复核原生工具组的 156 个原始判定，132 个有效、24 个跨事件替换，结果全同。
Python 158 项、Node 149 项测试通过，包括错误结果阻止后续派发、保持原游标并接受修正后的同 ID 续读。
[原始判定与单测日志](observations.json.gz)及[源码和输入摘要](change-validation.json)可在本次提交
用 `python3 -IB docs/evidence/serve-program-media-reader-20261216/verify.py` 核对。
