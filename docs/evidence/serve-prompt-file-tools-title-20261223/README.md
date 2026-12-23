# 独立验证含注册文件检索的项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/c5c9554cadfa836337eeaede397d3d18236d3845)保留[上一包](../serve-prompt-mcp-tools-title-20261223/README.md)的十六个文件。
本次更新的六个文件与[十文件包](../serve-prompt-file-tools-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。注册文件检索需保留资料库、筛选约束、结果可见性与审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `196ee2bcb3f7f80b29d71ea37da88067cbc52b29ca25d5131cddef2f0686527e`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/196ee2bcb3f7f80b29d71ea37da88067cbc52b29ca25d5131cddef2f0686527e/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-prompt-file-tools-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[文件检索与审批](../serve-prompt-file-tools-20261223/README.md)8,360 项。SDK 使用模拟传输，设备版本不变。

无需注册文件检索时可保留旧包。涉及这类记录时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 81789289bdcf899df6cf3adb9acdb363e282925f --project-title --check build/clients/017c15ddae7eea3e3a0fbe8694c1703343244ea8a34727904728e8090ece21f2/q4t-responses-project-title.tar.gz
```
