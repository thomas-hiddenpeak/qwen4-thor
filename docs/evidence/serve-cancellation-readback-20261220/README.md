# 取消确认丢失后的状态核对

[#959](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/959) · L1 · [调用方法](../../SDK_METHOD_COMPATIBILITY.md#取消后读取一次当前状态)

## 可以确认什么

用可信的原始取消路径发一次 GET，确认读取时同一目标的状态。保留原生状态拼写，并区分已取消、仍在处理、
以其他结果结束。状态不能证明取消来自哪次请求。错误、查无对象或回包不一致时保留未知，不重发取消。
此次只核对身份、公开对象类别、上级 ID 和状态字段。文件、用量、输出与账务需由相应读取器另行核对。

## 对照

[组合表](checks.csv)每行按 SDK、原方法和目标关联[历史矩阵](../serve-sdk-beta-recovery-20261219/sdk.csv)及相同版本的 GET。
原始矩阵中的 120 个单次发送组合继续保留。本次其中 24 个有独立的取消后状态观测。选择应用实际得到的
`batch_`、`evalrun_`、`run_` 和 `vsfb_` ID。Python 2.8.1、2.33.0 与 Node 6.34.0 的
Evals 取消沿用带 `/cancel` 的通用 POST。其余方法使用对应资源入口。

[样本](cases.py)取自 [Batch](../serve-batch-write-recovery-20261217/wire.json.gz)、
[Evals](../serve-eval-write-recovery-20261217/wire.json.gz)、[Threads 终态事件](../serve-assistant-search-citations-20261213/wire.json.gz)
和[向量库文件批次](../serve-vector-batch-presentation-20261130/capacity.json)。用真实资源作为回包，另构造状态投影、
错误对象、父 ID 冲突与传输故障。取消确认丢失和随后的 GET 均由内存传输模拟，未对这些历史任务执行操作。

Python 四版的同步、异步和 Node 两版各跑 86 组。检查单次 POST 断线后显式单次 GET 的路径、请求头、
无正文、重试计数和调用次数。[860 组观测](observed.json.gz)中 60 组已取消、40 组仍在处理、70 组其他终态。
450 组无效回包被拒绝，包含 202、206 与转义后重名的标识、对象类别和状态字段。
240 组重定向、断线或服务错误没有成功判定。另重放[前批](../serve-sdk-beta-recovery-20261219/README.md)
中 17 个入口的 510 组单次写入，要求与历史逐项相符。零实际 HTTP 和模型启动。无新的服务持久化结论。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/960#pullrequestreview-6427371081)发现，
工作负载身份可在 401 后重发一次，重试计数头仍为零。[修复前](identity-before.json.gz)取自
`5d0d035a6139fe41785ba26fbbd0d71b73dc5f31`，16 组 GET 或 POST 各发送两次。
[修复后](identity-after.json.gz)均仅发送一次，20 组静态密钥对照始终一次。Python 2.8.1 无该身份入口。
[Python](identity.py) 和 [Node](identity.mjs) 均模拟身份交换和 401，不使用真实凭据。
此处只覆盖三文件助手，SDK 内部接口变化后需重新验证。回退时避开旧版会重发的身份模式。

## 使用与复核

三个[单独交付的源码文件](helpers.json)与 Chat 和 Responses 八文件包分开。回退到
[`7c1f4052f`](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/7c1f4052f34839a2a1590f3424ad4ba3d0431178/tools/serve_responses)
的同名文件后，按原指南手动核对。不要用回退作为重复写入的理由。

在对应提交的仓库根目录运行 `python3 -IB docs/evidence/serve-cancellation-readback-20261220/verify.py`。
如需实际 SDK 内存回放，追加 `--sdk 版本配置.json`。配置按[六版版本键](../serve-discovery-interruptions-20261220/README.md#对照和复核)
指定解释器或 Node 的 openai 包目录。可用 `--source` 指向另一个含相对路径 `tools/serve_responses` 的交付根目录。
将 [types.mts](types.mts) 和对应版本的 `write_client.mjs`、`write_client.d.mts` 放入同一验证目录，
用 TypeScript 5.9.3 运行 `tsc --strict --noEmit --target es2022 --module nodenext --moduleResolution nodenext types.mts`。
[校验清单](change-validation.json)列出本次输入及证据。
