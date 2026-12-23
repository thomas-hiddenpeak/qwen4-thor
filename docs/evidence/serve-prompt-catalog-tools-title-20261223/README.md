# 独立验证含注册工具名称的项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/266bc248f922139ab5ddd46afdcc2e451d658dc1)保留[上一包](../serve-prompt-action-tools-title-20261223/README.md)的十六个文件。
本次更新的六个文件与[十文件包](../serve-prompt-catalog-tools-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。注册工具需保留命名空间说明、调用权限、选择和审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `fe603f0cfebddfeba95a7b509b7da0db0af76a21eb37366dabe28937622f494c`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/fe603f0cfebddfeba95a7b509b7da0db0af76a21eb37366dabe28937622f494c/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-prompt-catalog-tools-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[工具名称与选择](../serve-prompt-catalog-tools-20261223/README.md)7,280 项。SDK 使用模拟传输，设备版本不变。

无需注册工具名称时可保留旧包。涉及这类记录时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 34e6248ec10849ef7897c722d582b1f139e400f3 --project-title --check build/clients/e2bcf13514c296047b2abbd2103e6a84dea0944a016a755a4550724cd7f1486e/q4t-responses-project-title.tar.gz
```
