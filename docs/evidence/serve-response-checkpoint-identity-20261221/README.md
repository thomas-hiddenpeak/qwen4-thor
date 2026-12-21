# 恢复时核对响应归属

[#1137](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1137) · 2026-12-21 · L1 · A01、A07、A12、Q01

[操作](../../SDK_METHOD_COMPATIBILITY.md#恢复前核对响应归属) · [验证清单](change-validation.json) · [交接包](readback.json) · [单测](units.json)

## 变更和边界

同一 ID 的回包也可能与原进度不符。Python 和 Node 读取器对照已见创建时间、模型、父响应和会话。
先在本次读取中比对，通过后再推进公开游标。待定工具输出切换到内部游标期间仍保留原约束。
进度和不带对象标记的精简通知可以不含某些字段。它们不能改变已知值，也不能授权工具调用。
查回和完整终态不得抹去已确认的非空值。完整重放另需核对已见终态。

观察到任意归属字段后签发 `q4t_rc3`，只保存各项摘要。时间按有限双精度数统一，整数须在两端可精确表示的安全范围内。
省略的进度字段不建立新约束，显式空值会建立约束。对同一个任务保留原首帧、可信请求、签发版和执行记录。
旧读端无法读取新格式，回退至 `f1ea1a6752fd` 后，已有新令牌的任务仍使用 `3c96a0e1853d` 或暂停。
在旧格式和数字位置下，须另核对可信首帧。不能通过清空位置或重发请求消除错误。

## 验收

[项目查询](../serve-prompts-business-20261110/background-tool.request.json)只取请求体，
[原流](../serve-prompts-business-20261110/background-replay.wire)共 31 帧，用前三帧建游标。
保留原记录，另构造有父响应、带会话以及会话为空且时间含小数的样本。
每种条件都只用一次内存 GET，核实 ID、读法、查询参数和无重试。合法结果交付原工具，冲突不确认终态或移动公开位置。
普通和 beta，Python 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步，Node 6.34.0、7.47.0 异步。两端互读对方签发的令牌。
无真实网络、模型启动、外部工具、服务状态或设备包改动。

| 每包的 1,440 组场景 | [旧内存](live-old.json.gz) | [旧恢复](old-sdk.json.gz) | [新内存](live-new.json.gz)及[新恢复](new-sdk.json.gz)各自 |
|---|---:|---:|---:|
| 合法终态 | 240 交付 | 240 交付 | 240 交付 |
| 续读或查回中字段变化 | 600 交付 | 600 交付 | 600 拒绝 |
| 完整流内一致但与已知进度不同 | 300 拒绝 | 300 交付 | 300 拒绝 |
| 完整流内只改终态 | 300 拒绝 | 300 拒绝 | 300 拒绝 |

12 组双向令牌全部一致，含只传单一字段、选项与归属混合及原两种格式。
[首版](first-sdk.json.gz)把 Node 内部状态当成业务请求字段，误拒 48 次，已改用独立的读取状态。
单测另拦下两处问题，未带标记的通知须允许省略，没有观察过的会话不能在终态凭空记为空值。
[前次对照](../serve-prompt-checkpoint-20261221/README.md)的 [1,200 组](repeat-new.json.gz)和[300 组补验](repeat-review-new.json.gz)
逐项比较 SDK 判定、GET、游标和终态均不变。归属对照使用同一批已登记的方法，无新增写恢复声明。

## 无序号通知补验

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1138#pullrequestreview-6434323799)发现未传游标的精简通知跳过了本次读取的归属核对。
[原提交](slim-submitted.json.gz)在 160 次读取中全部交付工具。
[修正](slim-new.json.gz)后，用同一 ID 变更模型、父响应或会话的 60 次进度冲突在 GET 前拒绝，60 次查回冲突在唯一 GET 后拒绝。
40 次有效结果仍可交付。两端另用无序号流内终态核对，读端单测共 749 项。原 2,880 组和上轮 1,500 个对照保持一致。

## 从仓库根复核

```bash
d=docs/evidence/serve-response-checkpoint-identity-20261221
python3 -IB "$d/verify.py"
```

重跑时，`$old`、`$new` 指向已核对包的解包目录，目录下有 `tools/serve_responses`。
`$sdk` 为六个本地版本的映射文件，键为 `python-版本` 或 `node-版本`，值分别指向解释器和 openai 包目录。
首轮开发失败只复核保留的结果。

```bash
prev=docs/evidence/serve-prompt-checkpoint-20261221
out=.q4t-work/response-identity-repeat
mkdir -p "$out/repeat"
python3 -IB "$d/run.py" "$old" "$sdk" "$out/old-sdk.json"
python3 -IB "$d/run.py" "$old" "$sdk" "$out/live-old.json"
python3 -IB "$d/run.py" "$new" "$sdk" "$out/new-sdk.json" "$old"
python3 -IB "$d/run.py" "$new" "$sdk" "$out/live-new.json" "$old"
python3 -IB "$prev/run.py" "$new" "$sdk" "$out/repeat/new.json" "$old"
python3 -IB "$prev/run.py" "$new" "$sdk" "$out/repeat/review-new.json"
# $submitted 指向受审首轮 6eff9433e 的源码树或独立包的解包目录
python3 -IB "$d/run.py" "$submitted" "$sdk" "$out/slim-submitted.json"
python3 -IB "$d/run.py" "$new" "$sdk" "$out/slim-new.json"
python3 -IB "$d/verify.py" "$out"
python3 -B -m unittest tools.serve_responses.test_stream_client
node --test tools/serve_responses/test_stream_client.mjs
```
