# 项目查询丢失完整事件时停止接续

2026-12-20 · [#1057](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1057) · A07、A08、A12、Q01 · L2 · [验收回执](change-validation.json)

从主线取[完整示例](../../../tools/examples/response_project_receipt.py)和同版依赖。
[接续与回退](../../APPLICATION_SERVICE.md#客户端与恢复边界)适用于同步和异步 Python、Node。
新建的 v4 操作把版本纳入请求范围。独占操作锁内先追加帧，再把文件开头的 32 字节更新为最后一帧的摘要，最后同步文件。
核对从原操作推导的初始值开始，校验全部帧与文件开头的摘要后才交给读端。未收到事件时文件只含初始值。
Chat 重新分帧扩大了可确认的范围时，先完整写入新文件，再替换旧文件。原有单文件字节预算、权限和互斥不变。

## 原始失败和修复效果

[同一录制](probe.py)分别使用 `1306fa5a6` 的[旧版](before.json)和[新版](after.json)。
两份未截短的对照都能识别远端冲突。保留首帧、去掉后续完整帧时结果如下。

| 路径与冲突 | 文件字节 | 旧版 | 新版 |
|---|---|---|---|
| Chat 工具 ID 改变 | 814 缩至 357 | 读取资料并结案 | 停在原创建，未认领或读取 |
| Responses 收到数字 9 后原件为 792 | 3209 缩至 1275 | 查回后结案 | 停在两次创建，未查回或重复读取 |

两条路径均保留损坏文件，报告 `lookup_unresolved`。原件来自[历史登记](../serve-storage-guard-release-20261216/issued.json)，
预期读到 792。未更换设备上的 rev794。

## 本地核对

[Thor](host.json) 使用私有操作目录和本机真实文件系统，传输使用录制及内存应答，未启动模型或 HTTP 服务。
[回归输出](contracts.json.gz)包括 Python 95 项和 Node 21 项、版本绑定补验 2 项。
另在四版 Python 上各跑异步 Chat 8 项，在两版 Node 上各跑 21 项。
[四版 Python 的 Responses 合同](matrix.py)组合了同步与异步、普通与 beta、数字与严格 JSON。
32 组分别在查回前和离线核对时截短到五个不同的事件边界，320 次均未增加请求和读取。
还原完整测试副本后，每组只做一次 GET、全程读一次资料。Node 的结构化任务也覆盖普通与 beta。
测试包括短写、操作混用、取消、替换中断和首次拒绝后继续核对原件。

[进程交接](reopen.py)分别用新旧源码读写 Chat 和 Responses 操作、纯数字和结构化答案。
[八组记录](reopen.json)中，四个 v3 任务由新版接续，旧版仍能离线核对。
四个 v4 任务在接续前和完成后都被旧版拒绝，未改写目录或发送请求。
v1 至 v3 继续按旧格式读取，不补写过去未曾保存的摘要。
回退至 `1306fa5a6` 时，v4 操作保留本版读取器和全部原件。整份文件连同摘要被替换为同一操作的旧快照仍需独立记录识别。

## 复核

在仓库根目录运行 `python3 -IB docs/evidence/serve-project-event-tail-20261220/verify.py` 核对保存的结果。
需要复现时，在 Thor 上用下列命令把旧源码放入全新临时目录，再执行新旧对照。

```bash
d=docs/evidence/serve-project-event-tail-20261220
mkdir -p .q4t-work
w=$(mktemp -d .q4t-work/lookup-tail.XXXXXXXX)
git show 1306fa5a67cca5d65f7ac25d8d0cc0e6e30fdf92:tools/examples/response_project_receipt.py > "$w/old.py"
python3 -IB "$d/probe.py" "$w/old.py"
python3 -IB "$d/probe.py"
python3 -IB "$d/reopen.py" "$w/old.py"
```

[收集脚本](collect.py)整理本地回归输出。实机跨入口业务只参考原版 [Chat](../serve-chat-project-async-20261220/README.md) 和
[Responses](../serve-project-async-20261220/README.md) 的结果。此次未改动独立包、服务和设备。
