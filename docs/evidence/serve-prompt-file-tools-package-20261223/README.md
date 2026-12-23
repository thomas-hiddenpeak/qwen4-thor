# 核对注册文件检索的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的文件检索) · [项目标题验证](../serve-prompt-file-tools-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/c5c9554cadfa836337eeaede397d3d18236d3845)为 `c5c9554cadfa836337eeaede397d3d18236d3845`。
SHA-256 为 `d9c3e4c47489284b9c31c25e8862049580432242408612316a660304494480aa`。
与[前包](../serve-prompt-mcp-tools-package-20261223/README.md)相比，变更了 Responses 单轮与续答读取器及其类型声明。
共享文件与[八文件包](../serve-prompt-file-tools-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/d9c3e4c47489284b9c31c25e8862049580432242408612316a660304494480aa/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 8,360 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-prompt-file-tools-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。涉及注册文件检索的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 81789289bdcf899df6cf3adb9acdb363e282925f --tool-followup --check build/clients/db468e9e9c102252070b9d5e53ccdc6a8b368bafbe33a81867b6f2e001dcfaf0/q4t-responses-tool-followup.tar.gz
```
