# 独立验证含 MCP 审批历史的项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/97f9534fce1a6a2dfd01b5ce3e539868540fcafe)保留[上一包](../serve-action-project-title-20261223/README.md)的十六个文件。
本次更新的六个文件与[十文件包](../serve-registered-mcp-package-20261223/README.md)一致。
应用保留原审批和文档记录，核对历史时不执行动作。

从含本登记的可信检出构建与检查。SHA-256 是 `5486393ab13eb641a352fa2c0627b90917f9048728434fa207d7e22568b0df3c`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/5486393ab13eb641a352fa2c0627b90917f9048728434fa207d7e22568b0df3c/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-mcp-project-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[注册 MCP](../serve-registered-mcp-20261223/README.md)5,880 项。SDK 使用模拟传输，设备版本不变。

不涉及注册 MCP 历史时可保留旧包。涉及审批时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 43666135368a1365c8c08ac64da65533f55be474 --project-title --check build/clients/19ec7f7f64eea8ee34282e41cd13e01f71e8164e100ef1d85f363f7292617675/q4t-responses-project-title.tar.gz
```
