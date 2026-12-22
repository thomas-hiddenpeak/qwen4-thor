# 使用语音回答续聊或准备工具

[问题 #1362](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1362) 涉及 A01、A12 和 Q01。
保存的完整语音回包在转成历史 ID 后会丢掉转写，因此要在转换和调用校验回调之前发现损坏。
Python 和 Node 在 JSON、更改后再次使用的回答和 SSE 合并后检查完整转写是否满足
[原生语音历史](../../../src/server/chat_audio_history.cpp)条件。保留空增量、纯 ID 引用和已有工具结果。
没有增加外部依赖。服务仍负责确认原客户和引用有效期。客户端无法凭转写判断录音语义或核实 ID 归属。

## 交付和回退

[八文件包](readback.json)的 SHA-256 为
`3f1b92ffda0380f9de8c9038c98b79aeac8dfcab1533841e30fa9c38d2610482`。
只变更两个 Chat 读取器。按[生成和复核步骤](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)取用。
源码版的传输、存储回读和 OpenAPI 也已更新。项目校验器识别 `x-q4t-max-utf8-bytes`，
外部工具须另行核实 UTF-8 长度。设备 rev794 和十文件工具续答包未更新。

回退可使用提交 `9302bf7f269e8aa35da58ac040bed70fcd90cd7a` 及[上一包](../serve-sdk-project-defaults-20261222/README.md)
`31189308e7bf4975daee94d3c577dd801724e1179249db69866d04a760e68ca0`。
保存原始回包，按[续聊说明](../../SDK_METHOD_COMPATIBILITY.md#使用已有语音回答续聊)核对完整转写后再交付工具或引用。

## 本机 L1 对照

* [旧版](before.json)与[新版](after.json)各有 90 项。两种客户端各用 5 份输入，逐一核对 JSON、拼接 SSE、构造普通请求和结构化请求、追加终答、核对回包、准备工具、回填结果及回填错误。保留原始对象并另查纯 ID。语音取自 [07/json](../serve-chat-audio-output-http-20261118/README.md)，工具取自 06/tool。把两份记录放在一起、修改转写和拆成 SSE 都是实验构造。
* 合法原转写和正好 1 MiB 的多字节文本共 36 项，两版都通过。空串、内含 NUL 及多出 1 字节共 54 项，旧版仅在核对回包时拒绝两项空串，新版全部拒绝。异常参数校验回调由 6 次降为 0。未调用工具。
* 另复用[语音回包实录与反例](../serve-chat-audio-binding-20261215/README.md)，每组 6 份原始回包、27 份反例，分别经 Python 标准库与 Node SDK 6.34.0、7.47.0 回放。99 项含静默工具、双候选、结构化回答、语音和纯文本。每版的源码和隔离解包结果一致。HTTP 使用注入的传输，未启动模型或重新合成音频。
* Python 与 Node 客户端各 161 项、语音合同 10 项通过。验证时使用项目独占租约。一次构造的超大 SSE 单事件超出 Node 的事件上限，改为每段最多 65,536 个字符，按原上限核对合并后转写。

运行 `python3 -IB docs/evidence/serve-chat-audio-transcript-20261223/verify.py` 核对回执。
在项目独占租约内可依次追加上一包、当前包及含 `node-6.34.0` 和 `node-7.47.0` 安装目录的 JSON 文件，
回放两包及当前源码。使用对应提交，在有写权限的临时目录放置待验包。
