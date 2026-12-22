# Chat 工具整批拒绝后的中断恢复

[任务 #1319](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1319) · [应用写法](../../AGENT_TOOL_CLIENT_2026-11-02.md#python-在派发前拒绝整批工具) · [只读对账](../../SDK_METHOD_COMPATIBILITY.md#项目工具中断后逐项对账)

旧读取器看见没有执行记录的错误回填历史时，合法参数报 `incomplete tool batch was committed`，损坏参数报 `invalid JSON`。这类旧记录仍须核实。
现在 Python 应用可以在任何调用启动前，用独占的计划文件保存全批拒绝。
请求原件、响应原件、选择及每项反馈都参与核对。摘要不能替代可信写入方或证明外部工具的真实状态。

## Thor 主机短验

[驱动](driver.py)在独立目录复用[项目查询录制](../serve-chat-mixed-history-20261212/http.json.gz)中的工具声明、调用、结果、末轮格式和回答。
第一轮拒绝用新的调用 ID，分别使用原参数或损坏的参数。后续测试显式构造另一轮获准的调用，复用原结果，再接收结构化回答。
请求凭据、轮次、流式封装和故障为测试构造。762 是录制时的值。无模型启动、网络请求、外部工具调用或设备登记。

每个子进程持有私有目录写锁。父进程先验证读取器返回 `ACTIVE_RUN`，随后仅对该子进程发出 SIGKILL，回收后用两版读取器检查同一目录。
[38 条结果](outcomes.json)覆盖 JSON 和 SSE，各自使用两种参数。

| 中断处 | 例数 | 新版结果 |
|---|---:|---|
| 写入决定前 | 4 | 2 条原参数仍按未执行计划处理，2 条坏参数拒绝 |
| 临时文件已写，发布链接之前和之后 | 8 | 均保留现场，拒绝自动推断 |
| 拒绝发布完成，写历史前和写历史后 | 8 | 可恢复，拒绝 1 项，执行 0 项 |
| 仅有历史，缺少拒绝记录 | 4 | 均拒绝 |
| 下一轮只有启动记录 | 4 | 全部结果未知，仍须对账 |
| 最终字段类型错误或删除 SSE 终止标记 | 6 | 均拒绝 |
| 三轮回执齐全 | 4 | 完成，拒绝 1 项，执行 1 项，回答符合 schema |

所有场景均禁用自动重试。旧读取器在所有带新记录的案例中都拒绝恢复。
进程中断未模拟断电或磁盘损坏。上游断流未产生完整响应记录时仍按原规则处理。
仅交付源码助手，现有示例不会自行拒绝或恢复。回退时保留原目录和新版源码，旧记录不回填推测的决定。

## 核对

在本次提交执行 `python3 -IB docs/evidence/serve-tool-rejected-batch-20261222/verify.py` 可离线核对汇总。
重做主机短验时，在 Thor 仓库根目录用全新路径执行以下命令。该操作会保留各次中断现场。

```sh
set -eu
umask 077
dir=$(mktemp -d .q4t-work/verify-rejection.XXXXXXXX)
d=docs/evidence/serve-tool-rejected-batch-20261222
git show 9667d6c268690b32f12bad85c419ccb31f3d42de:tools/examples/tool_recovery.py > "$dir/old.py"
python3 -IB "$d/driver.py" "$dir/old.py" "$dir/journals" > "$dir/outcomes.json"
cmp "$d/outcomes.json" "$dir/outcomes.json"
```
