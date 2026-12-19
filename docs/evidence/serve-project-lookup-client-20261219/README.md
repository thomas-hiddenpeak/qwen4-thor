# 两轮项目查询只发送指定请求

[#887](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/887) 涉及 A07、A12、Q01。L1 覆盖同步 Python 示例。
从包含本记录的完整源码导入 `ResponsesReleaseLookup`，配套使用同版读取器。
[独立包](../serve-mcp-interrupted-20261219/README.md) `9e8691156593` 的读取器可用，八个文件不含示例或项目资料。
rev794 设备两包的读取器缺少单次请求保护。用这两份实际文件分别加载新版示例，均在建立目录和发送前拒绝。
没有修改服务或发布内容。

[首轮独立审查](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/888#pullrequestreview-6423792546)
另发现历史独立包 `b428eaac668c` 的同名函数仍允许跳转。取 `57a26c63a` 的 Python 读取器，
按[原始清单](../serve-response-control-targets-20261218/readback.json)核对摘要，放在示例导入路径首位。
在 `546a6e42b` 上用四版 SDK 的内存传输各给首发返回 307 和 308，八组都跟随跳转至 400。
改用与按 ID 查询相同的 `_response_api` 入口。该入口随 `c9816b377` 引入，已包含 `3daff8ae7` 的禁止跳转保护。
同一历史包八组复查均在建目录前拒绝。支持范围限上面的完整源码与已核验读取器。

## 首次失败与修复

在 `58603bdea` 对应的 32 个测试中，13 个错误和 5 个失败分布于 15 个测试方法。
[原始测试标识与观测](observation.json)保留子用例。两个独立包 `b0ac63a4f440` 和 `9e8691156593` 均可复现。
合成回执未回显原请求的推理与生成设置。替身在关闭重试时返回自身，无法模拟一次性的 SDK 请求客户端。
补齐真实回显和私有请求入口，同时验证删改设置不会认领工具。
35 项源码通过。核对独立包摘要并从解包目录加载读取器后，项目查询 11 项、工具对账 50 项、两轮查询 35 项通过。
最后 35 项与源码复用同一套用例。

另有真实 SDK 行为差异。首发和按键查回复用同一请求保护，避免 307 或 308 让 SDK 再发送一次 POST。
[回放](replay.py)用四版 Python SDK 的内存传输和[已存两轮响应](../serve-project-receipt-recovery-20261217/README.md)，
实际读取固定摘要的公开记录。每种重定向依次发生在工具首发、按键查回、回填首发、回填查回和最终按 ID 查询。
重定向目标固定返回 400。按键查回、排队、流中断和显式续读均由应用逐步发起。
四版共八组重定向对照，旧示例多发的 32 次 POST 全部消除。GET 仍只请求原 ID。
每组只读一次，最终取回该记录的发行号 792，再读本地证明无需发请求。
另四组默认查询参数对照，旧示例多发 8 次，新版首发和恢复均在发送前拒绝。
未接入外网、真实代理或模型。这里没有新增服务端恢复或设备发行结论。

## 复核与回退

在仓库根执行下面的命令。前两条只需系统 Python。重新回放时，分别使用装有
openai 2.8.1、2.33.0、3.42.1、3.55.1 的独立 Python 环境，以各自的解释器运行最后一条。
对照输出与归档的同版本条目。旧源码按摘要固定。

```sh
python3 -IB tools/ci/selected_unit.py tools/examples/test_response_project_receipt.py
python3 -IB docs/evidence/serve-project-lookup-client-20261219/verify.py
mkdir -p .q4t-work/project-lookup
git show 58603bdea:tools/examples/response_project_receipt.py > .q4t-work/project-lookup/before.py
python3 -IB docs/evidence/serve-project-lookup-client-20261219/replay.py .q4t-work/project-lookup/before.py
```

回退示例至 `58603bdea` 会恢复跳转和默认查询参数风险。停止使用该示例，保留原目录与原键对账，
不要重发未知结果的创建请求。无需更换主备包或回退记录格式。
