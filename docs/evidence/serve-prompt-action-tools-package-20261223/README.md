# 核对注册操作声明的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的操作声明和程序入口) · [项目标题验证](../serve-prompt-action-tools-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/ef6d4b1936dfdb8b16eed5a550db4ba0e83767cd)为 `ef6d4b1936dfdb8b16eed5a550db4ba0e83767cd`。
SHA-256 为 `562412de53dbc47f1224405f850de0c1cf52fcbe11c3f4c173df6fa1d6cc3d18`。
与[前包](../serve-prompt-code-tools-package-20261223/README.md)相比，变更了 Responses 单轮与续答读取器及其类型声明。
共享文件与[八文件包](../serve-prompt-action-tools-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/562412de53dbc47f1224405f850de0c1cf52fcbe11c3f4c173df6fa1d6cc3d18/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 9,400 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-prompt-action-tools-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。涉及注册操作声明的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 6649fc72fc8de2ed19e1399403a68dacae5af348 --tool-followup --check build/clients/c1d2def78f8008accb9ceae86ed202133dc7015ed9b96bd9a316a432c39f56dc/q4t-responses-tool-followup.tar.gz
```
