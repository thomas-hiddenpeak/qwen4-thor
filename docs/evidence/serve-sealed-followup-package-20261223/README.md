# 核对封存前文的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#区分封存前文和公开输入页) · [项目标题验证](../serve-sealed-followup-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/c6b21d0f73dd7f6870aa4deda2c8bc71b7a18b8c)为 `c6b21d0f73dd7f6870aa4deda2c8bc71b7a18b8c`。
SHA-256 为 `c46b3fc17e15035b086c56ae9f221381ec7aa778b390616d2dcbf704461a5f54`。
与[前包](../serve-agent-configuration-package-20261223/README.md)相比，更新 Python 和 Node 的共享读取器与续答助手。
共享文件与[八文件包](../serve-sealed-followup-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/c46b3fc17e15035b086c56ae9f221381ec7aa778b390616d2dcbf704461a5f54/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 3,400 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-sealed-followup-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。有封存前文的操作保留新版和独立快照。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 9044121d41df86539894035584927fd26c939a44 --tool-followup --check build/clients/2917e30b731b7c80751627e7f743659e4c09ed08d1c793db05d37b9df58bdf2a/q4t-responses-tool-followup.tar.gz
```
