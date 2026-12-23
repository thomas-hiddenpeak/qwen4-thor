# 先核对原请求的工具选择再交付项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/cba43cb28c37928a3409364f312d46f5ef6e58b5)保留[上一包](../serve-agent-tool-names-title-20261223/README.md)的十六个文件。
本次更新的四个文件与[十文件包](../serve-tool-choice-recovery-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。保留原始参数和结果 schema、严格模式、选择和审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `9d928379bbfdc203a9a31c88447a30ef39738fb52d2236c99c0a81d134cce9de`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/9d928379bbfdc203a9a31c88447a30ef39738fb52d2236c99c0a81d134cce9de/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-tool-choice-recovery-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[普通工具选择](../serve-tool-choice-recovery-20261223/README.md)6,120 项。SDK 使用模拟传输，设备版本不变。

保留原始工具选择、有效目录和独立历史。旧断点保留签发包，新任务使用新版，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 5e8e3e1730e3f43b025b93223b7786f4953f17be --project-title --check build/clients/dd6505df71dd53ab33b9e893e8f5edc9fa3bad50986eb337cdd03f9388b93744/q4t-responses-project-title.tar.gz
```
