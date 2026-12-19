# 断线后核对命令和解释器的已见片段

[#951](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/951) · A07、A08、A11、A12、Q01 · L1 · [操作说明](../../SDK_METHOD_COMPATIBILITY.md#托管检索或执行已返回后发生中断)

## 问题与交付

在基线 `b65fb783774d2085ce5e9e775746a257154cf6bb` 上，收到命令、结果行或解释器代码片段后中断，
按原 ID 查询非成功记录时可能接受可见冲突。完整条目已结束时的检查见
[前一组验收](../serve-shell-receipt-ownership-20261220/README.md)。
[新包](readback.json) `8b83d095098bcb1018d17e10c6913ad7ade67076adf4d5fc197dffd0be77c0fd` 只替换两端 Responses 读取器。
按[手册](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)核对八份文件。
回退到 `3d1bd144a4117bb7466483d07a1cfa3cbe09a3a421a778ab40ab728bf44de186` 时保留原记录与游标，未结束条目需要另行对账。

[命令执行器](../../../src/server/responses_shell_execution.cpp)发出输出增量时不写入结果行，
收到行结束事件才保存。失败记录可以缺少最后一行尚未提交的片段，已提交的行必须保留。
[命令工作进程](../../../src/server/program_worker.cpp)分别限制单条命令和本次派发的输出。
[解释器](../../../src/server/responses_python_execution.cpp)先发出代码再开始运行。
[中断](../../../src/server/responses_output.cpp)可使工具条目未关闭，不能据此推断命令执行结果。

## 原始记录与合成反例

[命令流](../serve-shell-file-citations-20261216/http.json.gz)来自直接和程序子调用。
[解释器流](../serve-responses-interpreter-visibility-20261209/responses.tar.gz)的创建、查询和重放具有相同的输出。
[构造脚本](verify.py)用归档事件构造失败、截断和按原 ID 查询取消的场景。
所有状态变更、片段冲突、历史重复和预算反例均为离线合成。
重用[前一组 Python](../serve-shell-receipt-ownership-20261220/read.py)及
[Node](../serve-shell-receipt-ownership-20261220/read.mjs)内存传输，限制为同 ID 的读取。
Python 2.8.1、2.33.0、3.42.1、3.55.1 各跑同步与异步，Node 6.34.0 和 7.47.0 各跑一次。

| [新旧包对照](observed.json.gz) | 两包一致 | 新包修正 |
|---|---:|---:|
| 直接与程序命令的输入片段、事件归属、输出通道、行提交和中断 | 510 | 650 |
| 解释器代码起点、增量、完成事件和终止状态 | 210 | 220 |
| 托管、本地与不透明历史的顺序、执行环境、上限和重复派发 | 280 | 320 |

每个包核对资源查询 150 组、连续流 550 组、beta 数字续流 530 组、断线 960 组。
新包在读取首帧前拒绝其中 80 组异常历史，另有 60 组在收到违规命令事件时立即拒绝，
同 ID 补查从 960 次变为 820 次。两包一致的 1,000 组中有 30 组均拒绝异常活动状态。
[程序子调用](../../../src/server/program_shell.cpp)总是写出本地环境或容器引用。
隐去或清空程序子调用环境的反例均拒绝，直接归档的相同变体仍可读取。
Python SDK 2.8.1 与 2.33.0 会把命令增量读成音频事件，额外的条目 ID 只存在于
`model_extra`，必须检查这个位置。[原生命令事件](../../../src/server/responses_api.cpp)
禁止该字段。[持久化中断收尾](../../../src/server/response_checkpoint.h)会关闭活动的命令和解释器条目。
逐项核对读取顺序、终态、游标、安全断点及不可执行的诊断。
另有 [Python 两种日志投影](visibility.py)各 32 次原始事件前缀与合成对照。
Python 266 项、Node 254 项读取器测试通过。没有运行回包中的命令或代码，
没有发起真实网络、推理、状态恢复或更换设备包。

## 复核

在对应提交根目录运行 `python3 -IB docs/evidence/serve-shell-fragments-20261220/verify.py` 核对归档。
使用[相同的版本文件与解包方法](../serve-shell-receipt-ownership-20261220/README.md#复核)，
将本组新旧包分别放在工作目录的 `new` 和 `old`。为命令附加 `--directory 工作目录 --sdk 版本文件`
会重放 SDK 并与归档比较。用 `python3 -IB docs/evidence/serve-shell-fragments-20261220/visibility.py 工作目录/new`
核对两种日志投影。
