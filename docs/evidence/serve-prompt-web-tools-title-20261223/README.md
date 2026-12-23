# 独立验证含注册网页搜索的项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/0a446849709a868feebb4f614700bf3a3554da27)保留[上一包](../serve-prompt-file-tools-title-20261223/README.md)的十六个文件。
本次更新的六个文件与[十文件包](../serve-prompt-web-tools-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。注册网页搜索需保留域名范围、原始查询、来源与结果投影和审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `1ea3b2471ca4ba329a54482f7c86e8e0858e8c3c2f5f1700ca6d8a2890fe86e2`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/1ea3b2471ca4ba329a54482f7c86e8e0858e8c3c2f5f1700ca6d8a2890fe86e2/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-prompt-web-tools-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[网页搜索与审批](../serve-prompt-web-tools-20261223/README.md)10,600 项。SDK 使用模拟传输，设备版本不变。

无需注册网页搜索时可保留旧包。涉及这类记录时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 57a21363a5cf5354282617534db072105f9176d3 --project-title --check build/clients/c0af9929e08da94921fc66c9712159a4decf40668766ab4da9d3cdbfeeda10df/q4t-responses-project-title.tar.gz
```
