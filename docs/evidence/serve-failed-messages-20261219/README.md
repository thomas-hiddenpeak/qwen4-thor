# 失败时保留已经看到的消息

[#882](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/882) · 2026-12-19 · Thor L1 ·
[独立包使用说明](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)

基线 `df315ddf3024e74ad3f397691bf3484a3a82ba4e` 上，已经输出文字后，失败终态可以改写正文、
拒答、发言者或消息 ID，读取器仍把游标标为结束。此前完成、截断和部分取消查回已有区间核对。
[新包](readback.json) `b0ac63a4f440` 对失败诊断也核对已见片段。仅两份 Responses 读取器与
[旧包](../serve-interrupted-call-20261219/readback.json) `8f15aaca9f96` 不同。

## 核对方法

[构造与核验程序](verify.py)使用[历史原生文本](../serve-responses-core-20261108/cpu-output-01/responses/text.wire)
的创建、进度、推理和消息事件。在指定位置截断，合成失败诊断和改写对照。
该原始样本的词元概率早于现有字节投影，直接读原数据会遇到概率合同错误。
这些文本对照统一选用不请求概率的视图，将该字段置为空数组。可见概率另用现行分片字节夹具做单元测试。
拒答、摘要、子消息和引用由合成事件覆盖。没有产生新的真实服务故障。

复用[Python](../serve-interrupted-call-20261219/read.py) 与 [Node](../serve-interrupted-call-20261219/read.mjs)
内存传输驱动。每版包覆盖 50 个输入，Python SDK 2.8.1、2.33.0、3.42.1、3.55.1 各测同步及异步，
Node SDK 6.34.0、7.47.0 各测一次。每包 500 次流读取，其中 160 次按原 ID 接续 JSON 读取。
[原始观察](observation.json.gz)逐项记录调用序列、返回状态、游标及可执行工具列表。

| 场景 | 配对数 | 结果 |
|---|---:|---|
| 只有诊断或起始事件、已见片段一致、后续内容增加、先完成的子消息 | 160 | 保留原失败状态，不交出工具 |
| 改写或丢失已见内容、移动位置、替换身份及归属、篡改可见引用 | 340 | 旧包误收，新包拒绝，游标保留在可重放位置 |

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/883#pullrequestreview-6423499987)指出
未传原请求时可替换引用的发言者。[首版候选](first-candidate.json.gz) `121db94c86b1` 在扩充对照中误收 20 组，
修正后其余 480 组判定不变。旧事件未提供姓名时仍可读取。

两端新增单测先复现了正文与词元概率被修改后仍提交游标。另测冲突后重放正确事件，
以及取消查回时的引用和概率。没有改变服务存储、真实执行、已部署版本或自动恢复策略。

## 复核和回退

从本提交根目录运行第一条 Python 命令核对记录。如需重新采集，先将两份已复核的独立包按原目录结构
解到 `$WORK/old` 和 `$WORK/new`。用[六版 SDK 路径表的键名](../serve-responses-progress-20261219/verify.py)
将 Python 解释器与 Node 包目录写入 `SDK_PATHS` 指向的本机 JSON 文件。

```sh
d=docs/evidence/serve-failed-messages-20261219
python3 -IB "$d/verify.py"
python3 -IB "$d/verify.py" --sdk "$SDK_PATHS" --directory "$WORK" --output "$WORK/replay.json"
```

回退时用 `client_handoff.py --source-commit df315ddf3024e74ad3f397691bf3484a3a82ba4e --build` 取旧包。
对照原始事件再采用失败诊断。业务执行结果仍应从执行台账确认。
