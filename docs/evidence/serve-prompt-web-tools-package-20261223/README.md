# 核对注册网页搜索的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的网页搜索) · [项目标题验证](../serve-prompt-web-tools-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/0a446849709a868feebb4f614700bf3a3554da27)为 `0a446849709a868feebb4f614700bf3a3554da27`。
SHA-256 为 `021ffea98bf02d2fa9cee869134ae8087da19ff4fc1e9ff8ccc4234576b7b277`。
与[前包](../serve-prompt-file-tools-package-20261223/README.md)相比，变更了 Responses 单轮与续答读取器及其类型声明。
共享文件与[八文件包](../serve-prompt-web-tools-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/021ffea98bf02d2fa9cee869134ae8087da19ff4fc1e9ff8ccc4234576b7b277/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 10,600 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-prompt-web-tools-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。涉及注册网页搜索的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 57a21363a5cf5354282617534db072105f9176d3 --tool-followup --check build/clients/9e516e9fc50468f9a994e90622047852a850f9bdfbd412ded0d5be310be313ee/q4t-responses-tool-followup.tar.gz
```
