# 会话引用合同的变更检查

2026-12-18，L1。修复只改公开合同、生成器或 Node 源码时可能漏掉两端数据表比对的问题。只影响[按变更选择验收](../../../tools/ci/check_change.py)，[当前独立包](../serve-conversation-public-shapes-20261218/README.md)、服务源码和登记版本均未变化。

| 触及的文件 | 增量检查 |
|---|---|
| 公开应用合同、生成器、Python 或 Node 读取器 | 直接运行生成器的 `--check`。多个输入同时改动只安排一次，不安装 SDK |
| 现有 SDK 条目样本 | 保留原生差分，另选会话引用的 4 项 Python 回归 |
| 仅状态页或仅原生条目处理器 | 原有选择不变 |

[变更前](before.json)与[变更后](after.json)的七组命令和证据等级逐一对比，无原有检查被取消或降级。[35 项策略测试](policy.txt)通过。临时复制合同与两个读取器，先确认原始状态能通过，再分别修改合同、Python 表或 Node 表，三次均触发错误且文件未被自动修复。限定变异位置到生成区后[单独复查](drift.txt)。不改设备配置，不重复跑模型或打包。

```bash
python3 -IB docs/evidence/serve-conversation-shape-selection-20261218/verify.py
```
