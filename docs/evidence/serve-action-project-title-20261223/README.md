# 独立验证含客户端动作历史的项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/d05b693154f6bc00697b9f0a4e54b1f73efabf12)保留[上一包](../serve-project-title-package-20261223/README.md)的十六个文件。
本次更新的八个文件与[十文件包](../serve-registered-action-package-20261223/README.md)一致。
应用保留原审批和文档记录，核对历史时不执行动作。

从含本登记的可信检出构建与检查。SHA-256 是 `19ec7f7f64eea8ee34282e41cd13e01f71e8164e100ef1d85f363f7292617675`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/19ec7f7f64eea8ee34282e41cd13e01f71e8164e100ef1d85f363f7292617675/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-action-project-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[历史动作](../serve-registered-actions-20261223/README.md)4,760 项。SDK 使用模拟传输，设备版本不变。

原有非动作历史可保留旧包。涉及这些动作时保留新版和原件，不要在回退时重做工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 21fd3aada52ec8253f206683b8ce528ef89101f5 --project-title --check build/clients/e9eb610e6c9845cf5d194b4ebd566cb03ce8ac9a9baf6391e6561ceda8cd662c/q4t-responses-project-title.tar.gz
```
