# 多代理输出与中断后的回查

[主单 #1216](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1216) · [使用和回退](../../SDK_METHOD_COMPATIBILITY.md#代理调用和子代理回答) · [交接摘要](readback.json)

## 交付给应用的内容

从同一提交取得 Python 或 Node 读取器，也可使用八文件独立包 `ebe6f191b535`。
[原生执行器](../../../src/server/responses_agent_execution.cpp)先发调用，再等待子任务，最后发结果。
中间可以出现子代理回复，执行中断可以留下尚无结果的调用。
读取器按调用 ID、动作和发起者配对，核对已出现的子代理回答。即使外层失败、截断或取消，已有结果也必须成立。
只保留调用时仍校验其参数是合法 JSON 对象。未完成的动作交给应用对账，保留错误、请求和原检查点。

调用和结果的条目 ID 及调用 ID 沿用[输入的 256 字节限制](../../../src/server/responses_input.cpp)，便于作为下一轮历史使用。
署名只含非空 `agent_name`，路径总长按[树中最多 512 个条目](../../../include/q4t/server/responses_output.h)和
[逐层追加](../../../src/server/responses_agent_tree.cpp)的斜杠及最多 64 字节叶名计算，含根名共 33284 字节。未署名的主消息继续可读。
Python SDK 会把代理调用解成消息模型，`model_fields_set` 有时只含 ID 和类型。读取器合并 SDK 保留的附加字段，
忽略 SDK 生成的缺省属性，拦截原文中的额外字段，包括显式的 `status: null`。
流事件和条目分别检查署名。精简输出正文仍可省略空标注与概率列表。

## L1 对照

[变体](variants.py)沿用[多代理原生记录](../serve-agent-probabilities-20261215/http.json.gz)
和[已有回放](../serve-agent-result-readers-20261216/cases.py)。保持响应 ID，分别改动调用、结果、子消息、事件和回查原件。
中断组从同一份输出构造诊断，流与终态同步改变。精简组保留独立的等待调用，不要求本轮发起子任务。取消只构造已存资源及断线回查。
[Python](worker.py) 与 [Node](worker.mjs) 使用实际 SDK 和内存传输，每个用例只允许读取。
覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0。

| 每版 SDK 每个渠道的观察 | 旧版 `4f2bba3fb4e6` | 新版 `ebe6f191b535` |
|---|---:|---:|
| 成功终态组中保留的合法记录 | 20 | 20 |
| 成功终态组中误收的异常记录 | 176 | 0 |
| 中断组中保留的合法记录 | 16 | 16 |
| 中断组中误收的异常记录 | 74 | 0 |
| 精简组中保留的合法记录 | 28 | 32 |
| 精简组中误收的异常记录 | 32 | 0 |
| 合计拒绝异常记录 | 65 | 347 |

[旧源码](old-source.json.gz)与[旧包](old.json.gz)、[新源码](new-source.json.gz)与[新包](new.json.gz)逐条一致。
每个版本每个渠道各 415 条。原有进度为 1 的用例中，冲突不推进终态游标。合法完整流到 23。
流内可确认的错误不再触发断线回查。回查取得的结果不消耗事件序号。
[406 项 Python 与 395 项 Node 单测](tests.json.gz)另覆盖部分回包、精简正文和 SDK 缺省值。
不覆盖实际网络或模型重跑、不可见的前缀和不同重放之间的诊断变更。后者见 [#1218](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1218)。

## 独立评审后的修正

[首评](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1219#pullrequestreview-6444550219)
指出三处边界。用相同的 415 条输入重放[首版独立包](review.json.gz)，每版误收 42 条、误拒 8 条。
其中十条原先把等待期间已看到子回答又报告额度耗尽当作正常错误。
实际先扣额度再执行，子回答出现后必须有对应的完成或截断结果，或因中断没有结果。
等待之前的旧回答不能排除执行失败。看到空或多段子消息时不再沿用旧值，保留主消息多段的能力。
Node SDK 从 JSON 读取缺少整个 `content` 的消息时在 SDK 内部报错，因此缺字段由两端读取器单测直接覆盖。
深层路径单测覆盖 15、16、511 层发起者和 512 层子回答，保留超长反例。

## 核对和回退

从仓库根运行 `python3 -IB docs/evidence/serve-agent-output-owners-20261222/verify.py`。
[生成器](package.py)的参数依次为源提交、空闲的新目录、旧包文件和六版 SDK 路径表。
生成器先核对两份归档，再分别解包和回放。当前提交可按[手册](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)单独生成或核验新包。
回退到[上一版](../serve-compact-agent-readers-20261221/README.md)时逐项核对原始署名、待完成调用、结果和子代理回答。
在途任务保留签发包，无法核对时暂停交付。本轮未变更 rev794 服务及随包客户端。
