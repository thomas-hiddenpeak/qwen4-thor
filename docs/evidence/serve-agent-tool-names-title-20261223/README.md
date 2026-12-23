# 先核对代理工具名称再交付项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/b29c9b1baae9f2891b6ac44e9dc3605c4f312e5e)保留[上一包](../serve-sealed-followup-title-20261223/README.md)的十六个文件。
本次更新的四个文件与[十文件包](../serve-agent-tool-names-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。保留原始参数和结果 schema、严格模式、选择和审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `9c9e4ea6d4625635b8d91d01f904c501844176ced631672dae274b01a43f46d3`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/9c9e4ea6d4625635b8d91d01f904c501844176ced631672dae274b01a43f46d3/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-agent-tool-names-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[代理工具名称](../serve-agent-tool-names-20261223/README.md)3,120 项。SDK 使用模拟传输，设备版本不变。

多代理任务保留原选择和有效目录。旧断点保留签发包，新任务使用新版，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 6e4c74ae3456f29b7af7a405f20ce662f4a9b5ce --project-title --check build/clients/8b60c4a866cc8026a2e82cf7130fe9a88c871fbd153e7f4e0e79338aecb5d9e4/q4t-responses-project-title.tar.gz
```
