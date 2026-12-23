# 先核对注册提示大小再交付项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/4bfe3719eb539def37313127f2f37ac768628756)保留[上一包](../serve-prompt-function-schema-title-20261223/README.md)的十六个文件。
本次更新的两个文件与[十文件包](../serve-prompt-size-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。保留原始参数和结果 schema、严格模式、选择和审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `b27eb34b964ba64c5ab3e1556c89218adcb13ccaf44b48c8106d4b58dc4c5ed0`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/b27eb34b964ba64c5ab3e1556c89218adcb13ccaf44b48c8106d4b58dc4c5ed0/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-prompt-size-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[原件上限](../serve-prompt-size-20261223/README.md)1,440 项。SDK 使用模拟传输，设备版本不变。

不使用注册提示时可保留旧包。涉及这类记录时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit c614bd220ace68d15281dfd0c7494b6e85f61c08 --project-title --check build/clients/06e2ab678bb1fd90cb54bceedc30dcbf9dcdd2d8face30e5a93ad994f4c2d99a/q4t-responses-project-title.tar.gz
```
