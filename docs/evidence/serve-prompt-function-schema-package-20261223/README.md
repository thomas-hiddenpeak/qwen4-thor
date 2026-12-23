# 核对注册函数约束的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册函数的结果与严格参数) · [项目标题验证](../serve-prompt-function-schema-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/13e182e61545f337f7fa77c74b4c4027a62df040)为 `13e182e61545f337f7fa77c74b4c4027a62df040`。
SHA-256 为 `69f04e236020c9b97b124dbb610979db105e55576e7393c7b85249889846b4dd`。
与[前包](../serve-prompt-catalog-tools-package-20261223/README.md)相比，更新了两端共享的 Responses 读取器及其类型声明。
共享文件与[八文件包](../serve-prompt-function-schema-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/69f04e236020c9b97b124dbb610979db105e55576e7393c7b85249889846b4dd/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 7,600 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-prompt-function-schema-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。涉及注册函数约束的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit ec3619f0c2be22a23c05e1001127676fe8e1232f --tool-followup --check build/clients/0c52f553e18cac656da0262ce8a85d7f38ab1bf944bf78c1f0e289e9da10b9ff/q4t-responses-tool-followup.tar.gz
```
