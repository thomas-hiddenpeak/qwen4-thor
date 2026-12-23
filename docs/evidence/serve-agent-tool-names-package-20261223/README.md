# 核对代理工具名称的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对代理操作与工具重名) · [项目标题验证](../serve-agent-tool-names-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/8beee6ecd9624ea0f850c3ef3a40341c865a6403)为 `8beee6ecd9624ea0f850c3ef3a40341c865a6403`。
SHA-256 为 `5ea03f8dfc05c0aeafcf6d5b1d7d84afc7daca2d09430b006f9f49b9bd46e76b`。
与[前包](../serve-sealed-followup-package-20261223/README.md)相比，更新 Python 和 Node 的共享读取器与续答助手。
共享文件与[八文件包](../serve-agent-tool-names-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/5ea03f8dfc05c0aeafcf6d5b1d7d84afc7daca2d09430b006f9f49b9bd46e76b/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 3,120 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-agent-tool-names-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。涉及多代理和同名工具的任务保留新版与完整目录。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 6e4c74ae3456f29b7af7a405f20ce662f4a9b5ce --tool-followup --check build/clients/047bbd610566383e7c690b70c46c4e2a93d925ae3e260251992fb66e3cca10db/q4t-responses-tool-followup.tar.gz
```
