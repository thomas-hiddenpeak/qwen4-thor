# 核对多代理配置的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对多代理配置和原查回选择) · [项目标题验证](../serve-agent-configuration-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/08d0602dd6e772412e193d97891aa19ee9eeb3ae)为 `08d0602dd6e772412e193d97891aa19ee9eeb3ae`。
SHA-256 为 `010c88e2dd9d3754ace1a3bc952349b37187d9fdea8a7f955b352f8d63809a7f`。
与[前包](../serve-retained-messages-package-20261223/README.md)相比，更新 Python 和 Node 的共享读取器与续答助手。
共享文件与[八文件包](../serve-agent-configuration-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/010c88e2dd9d3754ace1a3bc952349b37187d9fdea8a7f955b352f8d63809a7f/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 2,680 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-agent-configuration-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。有多代理配置的操作保留新版和提交时的命名选择。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit ccb91d5bd18d8b8b9210ad42e31166f12e92268f --tool-followup --check build/clients/1fb4b44f4a13ed5815df300a5b586dccebc878c7ddbcdad72e2a4c2eb5f8053a/q4t-responses-tool-followup.tar.gz
```
