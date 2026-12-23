# 先核对模板绑定再交付项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/580b701db63ce124ef59a2af28274c8c9a1f1bf5)保留[上一包](../serve-prompt-size-title-20261223/README.md)的十六个文件。
本次更新的四个文件与[十文件包](../serve-prompt-bindings-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。保留原始参数和结果 schema、严格模式、选择和审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `507e37110ef3d5a8641b5c80002a8366e22ef8804b453c4e2a686b9f95ac43f6`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/507e37110ef3d5a8641b5c80002a8366e22ef8804b453c4e2a686b9f95ac43f6/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-prompt-bindings-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[模板和原件](../serve-prompt-bindings-20261223/README.md)2,520 项。SDK 使用模拟传输，设备版本不变。

不使用注册提示时可保留旧包。涉及这类记录时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit fedec3ee2ed618b8fe6c9f34daad80c41cb929ce --project-title --check build/clients/b27eb34b964ba64c5ab3e1556c89218adcb13ccaf44b48c8106d4b58dc4c5ed0/q4t-responses-project-title.tar.gz
```
