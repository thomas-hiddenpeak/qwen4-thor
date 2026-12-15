# 宿主停止保护、Guardian 和流式客户端联合验收

本记录对应主线 `15357e67a`，前序为 [rev786](../serve-reader-provider-release-20261215/issued.json)。下列数据来自两份实际封包及其隔离短验。设备当前默认以[登记表](../../STATUS.md#当前实际默认)为准。

| 验收项 | 结果和边界 |
|---|---|
| 主包与回退包 | 新清单分别为 `61ed0dfe31a5`、`5b43be44ca04`。每侧 203 个分发文件中变化 9 个，含 2 个客户端和 7 个服务文件。另更新 Guardian 和原生构建清单。[主包](registration/distribution-primary.json) · [回退包](registration/distribution-fallback.json) |
| 停止和撤权 | [宿主交接](../serve-host-policy-handoff-20261215/README.md)的 60 项用例覆盖 19 种并发顺序，包括确认停止、停用再启用、旧指令落地及健康核心接管。逐项核对适用源码。两侧各用 170 个文件创建临时受保护副本，均拒绝改写过的入口，恢复后通过。[副本检查](registration/host-copy.json) |
| 心跳 | 两个 Guardian 均为 `e89e6bd05fe2`，20 个直接构建输入与[首次心跳验收](../serve-host-runtime-admission-20261215/README.md)一致。首次心跳缺失应记录监控降级，健康模型保持运行。临时副本已撤下，未安装系统单元或修改包外副本。 |
| 受管服务 | 单一 GPU 租约、隔离回环网络、每包各启动 1 次。共 4 次生成、8 个 HTTP 请求。两包通过真实工具读取 `docs/MODEL.md` 前三行，返回正确标题和行号。核对派发、调用归属、SSE 完成、存储一致、跨租户 404 和正常停止。436 个采样均有效，末次无模型，监控进程回收。[受管记录](registration/managed.json) · [租约](device.json) |
| SDK | 两份实物分别核对四版 Python、两版 Node 客户端。每版 10 个 Responses 案例覆盖推理、引用、MCP 目录、结果和审批策略，6 个 Assistants 案例覆盖消息、拒答和引用，合计 192 个场景。另对两份真实业务回包执行 160 个检查，含 20 次派发、20 次完整流、20 次中断恢复和 100 个反例。[分发回放](registration/readers.json) · [业务回放](registration/project-stream-sdks.json) |
| 任务接续 | 同角色两个方向的模型、模板和任务协议完全一致。四个跨角色方向匹配已有许可和[真实读任务记录](../serve-reader-task-continuity-20261215/records.tar.gz)。[实物核对](registration/task-preflight.json)没有新增许可和任务执行。 |
| 适用范围 | 仍有 [12 个方法](registration/method-surface.json)缺少真实资源。R07 整机操作暂缓，R09 未重启宿主。语音人工听感、R08 整服务内存硬上限和 24 小时运行均另列。 |

## 复用条件

按角色独立比对。主、备引擎仍是两个不同的二进制。各自的模型资源、推理配置、任务协议、HTTP 声明、原生入口、CUDA 探测、设备控制、实时工作进程及默认和轻量容量记录均与前序相同。86 个原生构建输入中只改变 Guardian 主程序。保留 [主角色](reuse-primary.json)和[回退角色](reuse-fallback.json)原始验收摘要，沿用四份容量证据。检查同角色双向迁移均无需许可，跨角色的自动许可方向互为逆向，畸形许可均被拒绝。

预检首次准备时发现接口声明的绝对路径指向旧副本，随后改为已验证的新包输入路径。核对脚本先后错误地把客户端归在通用文件清单、把 13 个客户端全部视为流式读取器。已按包格式分别核对全部客户端和 3 个流式文件。记录修正没有改动推理程序、接口声明内容或通过条件。所有失败均发生在启动模型和改写设备登记以前。

## rev788 登记

[设备回执](issued.json)和[登记步骤](registration/registration-intervals.json)已核对。主备分别沿用原角色的引擎和容量记录，版本选择修订号为 323，容量修订号保持 194。停止意图和客户状态保持不变，登记期间模型启动 0 次，GPU 租约已释放。随包接口另补充了[六版 Chat 媒体历史的序列化检查](../serve-chat-media-presence-20261215/README.md)。

## 离线复核

在包含证据文件的项目检出目录核对登记、停止状态、主备身份、GPU 租约和交接回执。两条命令都不启用模型、系统服务或维护窗口。

```bash
python3 -IB docs/evidence/serve-guardian-readers-20261215/registration/verify_issued.py
```

要重放原实机资格记录，在有完整 Git 历史的检出目录再执行下列命令。脚本将资格提交的输入临时解到 `build/`，执行当时的 `verify.py`，退出时清理临时文件。原验证器直接在新主线上运行会[拒绝变化后的清单](registration/current-tree-refusal.log)。[两次合并的对照](registration/qualification-replay.json)只发现长稳复核脚本的两个摘要变化。

```bash
python3 -IB docs/evidence/serve-guardian-readers-20261215/registration/verify_qualification.py
```

新设备启用自监护时应按实际选择的宿主入口准备并核对受保护副本。旧版独立副本不会因服务包登记自动更新。
