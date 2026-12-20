# Responses 首轮已结束时阻止重复工具派发

2026-12-20 · [#1059](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1059) · A07、A08、A12、Q01 · L2 · [回执](change-validation.json)

[使用说明](../../APPLICATION_SERVICE.md#responses-任务记录与手动接续)与[错误分类](../../APPLICATION_SERVICE.md#发行记录查询的错误处理)适用于同版完整源码。
请求身份、设置、工具声明和终态均通过检查后，若没有可执行调用，示例先以独占方式创建 `result`，
再在同一把操作锁内保存 `call-end`。两个文件只记录操作摘要、响应 ID、状态、分类和核对摘要，
不保留拒答正文和服务错误详情。重开先核对本地记录。单个记录丢失、写入中断或内容冲突时停止。
若整个操作目录回退、两份记录都被删除或存储无法建立第一份记录，必须依靠外部原件对账。

## 复现与核对

[对照脚本](probe.py)先用已存的真实项目查询响应生成合法拒答、取消、未完成和失败四种终态，
随后让同一响应 ID 出现可调用的工具。分别覆盖首发、按原键查回、按 ID 轮询及手工交接。
[原版 7059b137a](before.json)的 16 例均读取了资料，自动入口还发送了回填。
[本版](after.json)的 16 例均保留第一次的结论，零次读取或回填。
首次拒答返回 `lookup_refused`，其余三类返回 `lookup_no_call`。
使用的[历史发行记录](../serve-storage-guard-release-20261216/issued.json)为 792，设备 rev794 未变。
Chat 现有的拒答和工具冲突检查保持不变。无效回包不能提前终结有效查询。

[本机](host.json)使用私有目录和真实文件读写。[合同记录](contracts.json.gz)保留初次新增测试时两段断言放错函数出现的 `NameError`。
原断言移回后 Python 99 项、Node 23 项通过。另用[固定 Python SDK](matrix.py)在内存中跑四版各 32 组，
覆盖同步与异步、普通与 beta、直接返回的数字任务和轮询后返回的结构化任务。
两版 Node 分别执行 4 项，含普通和 beta 下的拒答、取消与正常排队任务。
未启动 HTTP 服务或模型。原有实机传输只引用[原始业务记录](../serve-project-async-20261220/README.md)。

[三组跨进程交接](rollback.json)核对自动、手工拒答和正常排队。
回退至 `7059b137a` 时，旧代码读到完整拒答记录只会报告未决，保留新版程序核对原分类。
旧程序的正常排队操作由新版接手，按 ID 读取、执行一次工具并回填，旧版仍能离线验证。
旧版从未保存的历史拒答无法补证。请保留原件、首次操作记录和配套源码。

## 复核命令

仓库根目录下用 `python3 -IB docs/evidence/serve-project-call-decision-20261220/verify.py` 核对记录。
在 Thor 上重做[版本交接](rollback.py)时可执行以下命令。[汇总脚本](collect.py)供收集本地输出时使用。

```bash
d=docs/evidence/serve-project-call-decision-20261220
mkdir -p .q4t-work
w=$(mktemp -d .q4t-work/call-decision.XXXXXXXX)
git show 7059b137ace35a6745a452cbddc1b599e5455468:tools/examples/response_project_receipt.py > "$w/old.py"
python3 -IB "$d/probe.py"
python3 -IB "$d/rollback.py" "$w/old.py"
```
