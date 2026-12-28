# Chat 和 Responses 单轮读取器 · 8 文件独立包

[#1684](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1684) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-语音请求与中断) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `cb164bae5df24646e46a19066a7b6edc9300fd21`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/daf194530895b914b27d38bab531a31250c8aca333230ac7e4051ebfae65817d/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-speech-contract-20261228/verify.py
```

使用[前版](../serve-stream-options-20261228/README.md)时，应用须在恢复前自行核实语音选项、事件归属、音频边界与转录。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 59043dfc546f94a126700030d37f8bc607ea9c3b --build
python3 -IB tools/ci/client_handoff.py --source-commit 59043dfc546f94a126700030d37f8bc607ea9c3b --check build/clients/bad72e2916b202aaf12ff271b2b2a8eddedd0aa3ac60e3ba4469493e15f23ca3/q4t-chat-responses-handoff.tar.gz
```

## 恢复前检查

从创建时的完整 JSON 核对 `q4t_audio`。省略表示不朗读，显式 `null` 非法。
只接受 `{"format":"pcm16","voice":"Ryan"}` 或把声音换为只含 `id` 的对象。可用性和授权由服务判定。
旧包可能在选项错误时仍交付工具，或在收到指向其他输出的语音事件后继续查回。
恢复旧任务时，应用须另查[选项、音频归属和完整转录](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-语音请求与中断)。
遇到不一致就停在最后可信位置。不要为找回语音而重建响应或重发工具。
从断点恢复只能验证可见片段，检查整个音频时请从原 ID 重读。

## 本次核对

[原始记录](../serve-responses-audio-20261212/execution.json)含 24 个事件、9 段音频和 72,960 字节 PCM16。
Python 2.8.1、2.33.0、3.42.1、3.55.1 各跑同步及异步，Node 6.34.0、7.47.0 各跑一遍。
用安装的 SDK 和内存传输核对普通及 beta 查询。语音用相同的 Thor 原始载荷切换查询参数，
未对 beta 服务重新合成语音。没有新增模型、听感、性能、长稳或设备验收。

| 新旧对照 | 对数 | 新读取器结果 |
|---|---:|---|
| [项目请求](operations.json.gz)的函数、自定义调用和结构化结果 | 300 | 原查询、工具或答案和游标不变 |
| 给相同请求加入显式空语音选项 | 300 | 发送前拒绝，保持断点 |
| [语音](recordings.json.gz)完整流、后缀、存储、非流式、预算、取消与中断 | 220 | 与旧包相同，允许同 ID 查回 |
| 指向无关对象、结束事件带增量 | 160 | 读到错误帧即拒绝，不再查回 |
| 转录被截断或拆成两次 | 40 | 截断时查回核对失败，重复时立即拒绝。游标停在 7 |
| 调用方先 GET，再传入错误的语音配置 | 80 | 读取已到达的回包时拒绝 |
| 首次评审后增加的合法片段和取消回包 | 40 | 对齐片段和保留原转录的取消均可查回 |
| 进度快照带空回执、音频后又追加正文 | 40 | 在错误处停止，不发补查 |
| 提前朗读后断流、错位的 Base64 片段、取消转录不符 | 60 | 查回后拒绝，分别保留位置 6、8、25 |
| 指定 `stream: true` 和 `q4t_audio` 后的全流读取、断点续读和首段 PCM 后中断 | 60 | 原 ID、结果和断点保持不变 |
| 只有父消息开头，还没有正文就出现 PCM | 20 | 拒绝，保留位置 1，不补查 |
| 仅含工具的响应，已选择朗读 | 40 | 省略回执时 20 组正常交付。显式空回执时 20 组拒绝 |

合计 1,360 对。首轮后的 260 对包括 220 对录音变体和 40 对纯工具样例。
上述严格流检查只传两项读取选项，未复现完整的创建请求。
[项目恢复](project.json.gz)另有 1,440 项，逐项与前版一致。
三个共享包各只改 Python、Node 的 Responses 读取器，交叉核验新旧包均拒绝。
纯工具对照在原件副本中移除调用后的助手消息。保留该消息并启用朗读却不返回录音时，两版都会拒绝。
项数按 SDK 入口及输入计数，同一原始录音的变体不计为独立实机请求。

[旧检查](../serve-response-audio-reader-20261214/verify.py)在前版和本版都会拒绝两个曾被接受的合成样例。
`tool-only` 缺调用标识和状态，`split-text` 缺后续规定的消息、说话人及推理字段。保留原记录与失败。
[兼容核对](history.py)先确认原始差异正好为这两个，再对副本补齐必要字段。
36 例中 12 个接受、24 个拒绝。依次在 24 个位置中断和模拟干净 EOF，按原 ID 恢复。

```sh
python3 -IB docs/evidence/serve-speech-contract-20261228/history.py
```

[采集器](collect.py)使用已核实的独立解包目录，工作目录下 `reader/old`、`reader/new`、
`followup/new`、`title/new` 分别存放完整应用目录。第二个参数是本机 JSON 映射，
`python-版本` 指向解释器，`node-版本` 指向 openai 包目录。按项目 GPU 互斥规则对整段 SDK 采集持锁。
日常复核只需执行上方 `verify.py`，它逐条比对已记录的请求、结果、游标和终态，无需安装这些 SDK。
