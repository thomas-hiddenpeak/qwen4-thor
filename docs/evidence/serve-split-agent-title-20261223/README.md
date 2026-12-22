# 独立验证含分段代理历史的项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/e175518d968fbcdede7083af415f9608496f933c)保留[上一包](../serve-prompt-agent-title-20261223/README.md)的十六个文件。
本次更新的三个文件与[十文件包](../serve-split-agent-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。分段历史需保留模板边界、原始参与者和选择头。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `58ff25e1c83e522a6a2364ab797fc0b7f2e1679ef3b1947dcbb811d05c04d5ad`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/58ff25e1c83e522a6a2364ab797fc0b7f2e1679ef3b1947dcbb811d05c04d5ad/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-split-agent-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[跨段调用与原件引用](../serve-split-agent-20261223/README.md)3,360 项。SDK 使用模拟传输，设备版本不变。

无需跨段配对时可保留旧包。涉及这类记录时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit f0a21736aa9de867d2282d7af10b2c19340b116a --project-title --check build/clients/3c8c192085ba280fa343b0415765466781b8e674231a9f3f7e1393f59b5cca0a/q4t-responses-project-title.tar.gz
```
