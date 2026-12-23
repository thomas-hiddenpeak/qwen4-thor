# 工具摘要修复后的双包容量与迁移资格

[#1465](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1465) 在签封前核对
[#1476](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1476) 和
[#1479](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1479) 改动后的两套引擎。
[已登记的 rev794](../serve-combined-delivery-20261217/issued.json) 保持停止。新记录仅用于下面的候选。

| 角色 | 实测配置 | 独立源码提交 | 生产引擎 SHA-256 前缀 | Python SDK |
|---|---|---|---|---|
| 主包 | v227 → v231 | `c9077343d07f` | `fb2ae6433a9b` | 2.8.1 |
| 回退包 | v226 → v230 | `5572ebfa5399` | `434920f5b8c9` | 2.33.0 |

[构建计划](native-plan.json)固定于 [a418e88a3](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/a418e88a3e15774a457419bfb10e5f936ba4e7e4)。
两条父链独立导出，各含 1,159 个生产输入。与[上次原生候选](../serve-native-continuity-20261223/README.md)对比，
130 个协议变化项中仅摘要压缩的 3 个文件再次变化。保留回退包专有的 3 项 Evals 输入。
[两套生产程序](programs.json)使用[已修正的原生入口](../serve-paired-ingress-20261223/README.md)。
原 v228 和 v229 记录继续用于原候选。

## 实机与失败记录

[首轮](insufficient.json)的主包两组通过，回退包常规配置在分配前观察到 119,909,343,232 字节可用，
低于 120,783,008,684 字节要求。程序拒绝启动，进程退出，端口释放，登记未变。
此租约失败，未将其中的通过项拼入新记录。

[复验驱动](capacity.py.txt)先跑两套常规配置，再跑两套轻量配置。每次启动前
[连续采样四次](available.jsonl)，可用内存均达到原门槛再加 512 MiB，才启动下一进程。
等待只发生在验收驱动。服务保留 2 GiB 余量和原准入策略。该项测量不证明整机物理内存硬上限。

[同一租约](lease.json)下的[四组实测](device.json)共启动 4 次、52 条 HTTPS 请求、14 次模型请求。
每组通过原生 TLS 入口核对能力、项目文档查询、引用与存储结果、异租户拒绝。
常规配置还核对委派、直接和程序化工具、文件下载与重放。
484 次 NVML 采样成功。退出时 4 个进程均正常回收，受管 CUDA 记账归零，20 项保护文件未变。

[主包](primary-verification.json)和[回退包](fallback-verification.json)各核验 130 个拒绝样本。
[主迁移记录](primary-registry.json)和[备迁移记录](fallback-registry.json)使用隔离目录，
只允许从 rev794 显式扩展，拒绝自动、隐式升级和退回旧能力。两新角色间可显式或自动迁移。
这组检查没有切换设备。签封后仍须以实际包核对六向任务、压缩历史、部署条件、托管回退和阶段 CI。

## 复核

在此提交的仓库根目录运行，仅读回证据和执行 CPU 迁移用例。

```sh
python3 -IB docs/evidence/serve-tool-delivery-20261223/verify.py
python3 -B -m unittest tools.serve_recovery.test_profile_migration
```

两条命令不载入模型。回退时保留旧登记与已核验的匹配包，撤销新增的两项配置绑定。
