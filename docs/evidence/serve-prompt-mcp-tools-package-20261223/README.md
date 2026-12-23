# 核对注册 MCP 目录的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的-mcp-目录) · [项目标题验证](../serve-prompt-mcp-tools-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/498b69d1ad2075a2514ddd835e28ef96c09de879)为 `498b69d1ad2075a2514ddd835e28ef96c09de879`。
SHA-256 为 `323fe9222cdc08e3fc746eebabdb569fc64151df5c5e0d4971d50a1d27b4c20a`。
与[前包](../serve-split-search-package-20261223/README.md)相比，变更了 Responses 单轮与续答读取器及其类型声明。
共享文件与[八文件包](../serve-prompt-mcp-tools-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/323fe9222cdc08e3fc746eebabdb569fc64151df5c5e0d4971d50a1d27b4c20a/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 7,360 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-prompt-mcp-tools-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。涉及注册 MCP 目录的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit e37a8dfaef17f61c37995ad54710d4ad527a2f7e --tool-followup --check build/clients/f9445e6fde07b1809dbfbf225f6c6d6d6a1898076cc6d49d5711d541aa9f904f/q4t-responses-tool-followup.tar.gz
```
