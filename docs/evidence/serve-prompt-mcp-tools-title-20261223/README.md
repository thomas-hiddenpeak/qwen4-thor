# 独立验证含注册 MCP 目录的项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/48258988f26606ca40ee8dd7734202e7864c8046)保留[上一包](../serve-split-search-title-20261223/README.md)的十六个文件。
本次更新的六个文件与[十文件包](../serve-prompt-mcp-tools-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。注册 MCP 目录需保留公开声明、审批原件和选择头。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `a67ced764b402d27c082190731c3e5e02ba4696f42bffc1a314fc6d2bdd42211`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/a67ced764b402d27c082190731c3e5e02ba4696f42bffc1a314fc6d2bdd42211/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-prompt-mcp-tools-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[注册目录与审批](../serve-prompt-mcp-tools-20261223/README.md)5,920 项。SDK 使用模拟传输，设备版本不变。

无需注册 MCP 目录时可保留旧包。涉及这类记录时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit e37a8dfaef17f61c37995ad54710d4ad527a2f7e --project-title --check build/clients/a4ed0b908cb8260662f1ebeb8c216ae0a40c66897857483044f0ceaf2541b3b3/q4t-responses-project-title.tar.gz
```
