# 独立验证含注册操作声明的项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/59db5da8366ae4eb631a7fb65b07c28b387b9e22)保留[上一包](../serve-prompt-code-tools-title-20261223/README.md)的十六个文件。
本次更新的六个文件与[十文件包](../serve-prompt-action-tools-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。注册操作需保留原工具顺序、环境、调用权限与审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `b51dae042a932cb7b782a7e2234e8eacd90b05424eb45fcd818972245b47a6f7`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/b51dae042a932cb7b782a7e2234e8eacd90b05424eb45fcd818972245b47a6f7/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-prompt-action-tools-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[操作声明与程序入口](../serve-prompt-action-tools-20261223/README.md)9,400 项。SDK 使用模拟传输，设备版本不变。

无需注册操作声明时可保留旧包。涉及这类记录时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 6649fc72fc8de2ed19e1399403a68dacae5af348 --project-title --check build/clients/15505c90b50a979b681d735e63d0bc6d31cf6666a87f31ff371d20ec7a5710ee/q4t-responses-project-title.tar.gz
```
