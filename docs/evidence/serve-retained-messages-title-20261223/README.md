# 先核对历史消息再交付项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/124993372e07a8cd2582f76d6bff04467067cafe)保留[上一包](../serve-submitted-messages-title-20261223/README.md)的十六个文件。
本次更新的两个文件与[十文件包](../serve-retained-messages-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。保留原始参数和结果 schema、严格模式、选择和审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `bbf85c8f883640b768c5e2808129b2d41bbd18c50c81d1fae6fcee5c6e119477`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/bbf85c8f883640b768c5e2808129b2d41bbd18c50c81d1fae6fcee5c6e119477/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-retained-messages-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[历史消息](../serve-retained-messages-20261223/README.md)4,840 项。SDK 使用模拟传输，设备版本不变。

引用原件和前序页面分开保存。旧断点保留签发包，新任务使用新版，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 329a0415a168ffa71598f218c66eea2d1ff1d56c --project-title --check build/clients/7d86eba5c2f40e16ec9e480fa8ca411fcf41f6984ac0ac59c9cf2e2842365abe/q4t-responses-project-title.tar.gz
```
