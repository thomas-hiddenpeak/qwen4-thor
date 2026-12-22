# 核对注册提示中已结算客户端动作的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#读取注册提示中已结算的客户端动作) · [项目标题验证](../serve-registered-actions-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/d05b693154f6bc00697b9f0a4e54b1f73efabf12)为 `d05b693154f6bc00697b9f0a4e54b1f73efabf12`。
SHA-256 为 `7d7fa2a30598f463d9c3e9be49b059d8c05969ce5a6991714e2c114da6889807`。
与[前包](../serve-history-package-20261223/README.md)相比，变更了 Responses 单轮和工具续答读取器、对应类型声明及历史页字段检查。
共享文件与[八文件包](../serve-registered-action-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/7d7fa2a30598f463d9c3e9be49b059d8c05969ce5a6991714e2c114da6889807/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 4,760 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-action-project-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。上一版能核实缓存、压缩与访问设置，涉及客户端动作历史的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 21fd3aada52ec8253f206683b8ce528ef89101f5 --tool-followup --check build/clients/0fa4d56f17929a19912737b6e6a376a1c3f784b8fe50dc0bc12ca08a8f8137dd/q4t-responses-tool-followup.tar.gz
```
