# 中断查回时核对已返回的客户端结果

[主单 #1239](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1239) · A01、A07、A08、A11、A12、Q01 · L1 · [客户端动作](../../SDK_METHOD_COMPATIBILITY.md#客户端动作的结果) · [审批决定](../../SDK_METHOD_COMPATIBILITY.md#核对附加的审批决定)

使用同提交源码或按[取包步骤](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)验证的[八文件独立包](readback.json) `09f0272acc19`。
原设备仍是 rev794。本次不更换程序，不重新执行命令、补丁或 MCP 操作。

## 收到失败、未完成或取消状态时

整轮停止时，先前的动作可能已经执行。保留原始请求、同一租户的可信历史、执行账本和最后核对过的游标。

- 若已有函数、自定义工具、本地命令或补丁的结果，核对可见的条目、原调用和已有回执。失败补丁可省略输出。省略、显式空值和空文本仍要区分。
- 若有附带审批决定，检查提案、决定和理由，已拒绝同样要查。决定可以先于实际执行回执出现。仅凭决定不能证明操作成功。可见的实际执行须与已知决定相符。
- 保留不含结果的诊断或未完成标记。合法非成功状态不交付新动作或有效结构化答案。已返回结果与原件冲突时报告协议错误，保留原进度，先核实执行情况。未知历史仍有赖业务账本。
- 回退至[上一包](../serve-terminal-screenshots-20261222/README.md) `4410430f2f9e` 后，由应用另核对上述非成功状态中的回执。已有任务保留签发包。

## 验证方法和结果

[用例](cases.py)复用 82 个[函数与自定义工具](../serve-response-result-owners-20261221/cases.py)、[补丁与本地命令](../serve-client-action-receipts-20261221/cases.py)对照。整轮成功时 26 个合法、56 个冲突。旧包只改整轮状态即放过全部冲突。
另取[项目查询中的批准、拒绝及实际执行记录](../serve-mcp-decision-echo-20261221/cases.py)，构造 18 个带决定的对照。组合后的资源、流和故障是离线夹具。没有向实际服务发请求。

[采集程序](collect.py)校验两包与各自八个成员。沿用 [Python](../serve-terminal-screenshots-20261222/read.py) 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步，以及 [Node](../serve-terminal-screenshots-20261222/read.mjs) 6.34.0、7.47.0，走真实 SDK 和内存传输。每包 3,104 个场景，普通和 beta 各半，合计每包 31,040 次读取。JSON 查回包括 GET 和原键仅查回，流式包括完整流、数值续读、断流后同 ID 查回和按键查流。取消只走 JSON。

| 整轮状态 | 回退包接受 | 新包保留 | 拒绝冲突 |
|---|---:|---:|---:|
| 失败 | 13,120 | 4,400 | 8,720 |
| 未完成 | 13,120 | 4,400 | 8,720 |
| 已取消 | 4,800 | 1,680 | 3,120 |

[观察](observed.json.gz)核对响应、发送顺序和次数，拒绝时未提交错误终态。合法的 10,480 次读取保持。两端各有一处旧断言要求在已知审批冲突的失败轮次直接返回空答案。保留原冲突作为协议错误对照，另以匹配的历史核对空答案。针对性复验 Python 59 项和 Node 5 项通过，含独立的托管命令配对和中断检查。

## 首审修正

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1240#pullrequestreview-6446843675)发现无法解析的历史引用可能掩盖同一轮里已经明确的调用 ID。
在原 100 个场景之外，按调用和结果的前后次序、相同和不同调用 ID 补四个场景。
[首审包](first-readback.json)与回退包的[新增对照](first-review.json.gz)各 1,120 次，均放过 560 次冲突。
修订后冲突全部被拒，其余 560 次仍可读取。未收到实际结果时继续保留中断诊断。
[服务托管函数](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1241)由单独的读取逻辑处理，配对问题另行修正。

## 未完成调用的标识

[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1240#pullrequestreview-6446911116)指出调用参数尚未写完时已有的调用 ID 也能证明冲突。
[第二版](second-readback.json)的[新增记录](second-review.json.gz)保留了 960 次 JSON 查回，其中 480 次漏判同 ID 冲突。
最终版逐项拦截，另 480 次不同 ID 返回不变。补上缺少 ID 的诊断与终态事件游标对照。
## 本地命令的别名

[本地命令合同](../../../include/q4t/server/local_shell_history.h)同时占用条目 ID 和调用 ID。旧结果不能借用本轮命令的任一别名，结果条目 ID 本身也不能指向另一个本地命令。其他工具不受本地命令条目别名限制。
[第三版](third-readback.json)的[新增对照](third-review.json.gz)保留 480 次别名冲突和 480 次合法返回。两端单测还覆盖成功终态。

合计每包 31,040 次。采集脚本可独立执行全组，实际复用先前已核对且未变的回退包观察。

在仓库根目录复核记录。

```bash
python3 -IB docs/evidence/serve-interrupted-receipts-20261222/verify.py
```
