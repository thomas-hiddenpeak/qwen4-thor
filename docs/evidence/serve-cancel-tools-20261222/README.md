# 后台回答取消时核对保留的工具结果

[#1287](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1287) · A07、A08、A12、Q01 · L1。
基线 `d9888e91d4716cd74940cf92e69a523979392e4f`。[八文件独立包](readback.json) `d9892c68e1e0`，回退[前一包](../serve-prompt-scores-20261222/README.md) `6ff85750d140`。
本次只调整 Python 和 Node 读取器与类型声明。未更改服务器、设备、存储、工具执行或自动重试策略。

## 依据和影响

[取消入口](../../../src/server/responses_api.cpp)调用[任务管理器](../../../src/server/responses_jobs.cpp)后直接发送[保存的回答](../../../src/server/responses_state.cpp)。
[公开回包处理](../../../src/server/responses_output.cpp)仍移除内部凭据。
[创建视图](../../../src/server/responses_file_search_view.cpp)和[显式查回](../../../src/server/conversation_state.cpp)才按选择项过滤工具字段，并可从独立网页上下文[生成图片结果](../../../src/server/responses_web_context.cpp)。

原读取器按创建选项解释取消回包。使用已留存的 SSD 检索记录，模拟未选择展示结果的后台任务，完整回包被拒绝，改成空值后被接受。
现按[文件结果](../../../src/server/responses_file_search_output.cpp)、[网页动作](../../../src/server/responses_web_search.cpp)和[解释器日志](../../../src/server/responses_python_execution.cpp)的保存方式核对。
工具执行中途停止时没有已完成的结果。搜索动作可以保留空来源。已完成工具的结果随任务保留。概率和加密推理仍按原请求或提示版本判断是否生成。
取消回包可能包含文档正文、网址和日志。请按原数据权限保护原件，避免直接写入日志。

按[客户端操作说明](../../SDK_METHOD_COMPATIBILITY.md#核对取消返回的工具结果)分别处理一次取消和后续 GET。
回退旧包时保留原请求、原始回执、签发检查点的读取器和业务处理记录。用原 ID 显式选择所需字段再查，绝不重复取消、重建任务或根据已取消记录执行工具。

## 对照

[场景](cases.py)取自 Thor 的[文件搜索](../serve-file-search-business-20261112/included.wire)与[隐藏流](../serve-file-search-business-20261112/hidden.wire)、[解释器](../serve-responses-interpreter-visibility-20261209/responses.tar.gz)及[网页图片](../serve-web-search-image-results-20261209/native-http.tar.gz)。
另复用程序解释器的[原生取消与存储回包](../serve-program-python-20261212/recovery-wire.json.gz)及[续接记录](../serve-program-python-20261212/execution-wire.json.gz)。
`program/native` 按[原驱动](../serve-program-python-20261212/recovery.py)重建创建体，使用原取消 JSON。当时子任务项尚未发布。
其余组合在原件上构造后台标记、排队帧、选择项、工具中断、取消状态和冲突。程序子项用原 ID、代码与实际容器，构造公开的固定声明，不发送任何原密钥。
用同一份网页记录的仅来源视图模拟存储原件，另用图片和组合投影核对 GET。
本轮没有发起真实取消，也未验证服务器并发或重启。

[Python](read.py) 2.8.1、2.33.0、3.42.1、3.55.1 各做同步和异步，[Node](read.mjs) 6.34.0、7.47.0 各一组。
每种方式 226 项，普通和 beta 各 113 项。进程内校验方法、路径、重试次数、参数和空取消正文。
每包 1,740 次单次取消、360 次 JSON GET、100 次流式 GET，另有 60 项在发出请求前拒绝。所有重读均无可派发的客户端调用。

| 结果 | [旧包](old.json.gz) | [新包](new.json.gz) |
|---|---|---|
| 合规的 980 项 | 540 项通过，440 项误拒 | 980 项通过 |
| 冲突的 1,280 项 | 900 项拒绝，380 项误放 | 1,280 项拒绝 |
| 其中 100 次流式查回 | 文件末序号 81，解释器 18，网页 16 | 结果与游标完全一致 |

反例包括目标错位、声明和引用冲突、数量和格式异常、未完成工具提前暴露结果、取消状态包含完成时间，以及网页图片替代来源。
另有 Python 462 项、Node 443 项及 TypeScript 严格检查，覆盖截图来源、普通 GET、错误及已签发的读取合同。

## 首审与修正

[独立首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1289#pullrequestreview-6453186334)发现取消、失败及截断分支提前返回。
现在对已保存的工具继续检查授权、[关闭状态](../../../src/server/response_checkpoint.h)及可确定计费的调用。
[文件检索](../../../src/server/responses_file_search_execution.cpp)和[网页检索](../../../src/server/responses_web_execution.cpp)执行失败仍占用预算，超额跳过的搜索不计。
[程序](../../../src/server/responses_program_execution.cpp)及其执行的解释器各占一次。没有结束证据的操作不等于已经执行，隐藏工作仍由服务计量。

- [首次扩展记录](invalid-usage.json.gz)的截断夹具缺少用量，60 个正例及 60 个冲突例均提前拒绝。补回原用量，去掉不属于检索跳过机制的解释器组合。
- [首审候选复现](first-head.json.gz)来自 `5f8ec5274`。解释器原请求没有显式次数上限，最初标作超限的 40 项其实符合设备上限。最终矩阵以 `unbounded-` 保留这 40 项，并单独将原请求与回包同步设为 1 验证超限。旧候选在可以对照的 1,860 项中放过 340 项冲突。上表另与主线旧包比较。
- 两端旧单测各有两项把两次完整托管调用放在一次预算内。原输入保留为拒绝用例，另用两次预算核对原来的切分、身份和游标。失败不会确认流式终态。

[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1289#pullrequestreview-6453250035)补查了程序解释器。可见的中断子项已占用程序和子调用两个名额。
直接调用在条目发布前已通过预算准入，不能从该条目推断执行成功。已声明的解释器仍须允许程序调用并匹配[固定容器 ID](../../../src/server/responses_python.cpp)。
无当前声明时允许封存续接。自动容器的实际所有权和封存定义仍由服务校验。旧包即使显式 GET 也须人工复核授权、终态与整轮预算。

## 复核

在对应提交运行 `python3 -IB docs/evidence/serve-cancel-tools-20261222/verify.py`，逐件检查客户端摘要、用例、结果、请求次数和末序号。
重新[采集](collect.py)沿用[前期的目录约定](../serve-effective-settings-20261222/README.md#复核)。将两版归档和解包目录放在同一个工作目录，
提供六版 SDK 的路径映射。使用本节的新旧摘要和本次脚本，应用侧按[独立包说明](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)取包。
