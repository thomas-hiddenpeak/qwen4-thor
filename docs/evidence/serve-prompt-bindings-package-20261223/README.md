# 核对模板绑定的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对模板绑定和消息原件) · [项目标题验证](../serve-prompt-bindings-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/580b701db63ce124ef59a2af28274c8c9a1f1bf5)为 `580b701db63ce124ef59a2af28274c8c9a1f1bf5`。
SHA-256 为 `c5a82f69ef59634a92039a6aca1d7d495bcafa0bfa8eaa94e6c466b54798cede`。
与[前包](../serve-prompt-size-package-20261223/README.md)相比，变更了 Python 和 Node 的单轮读取器及续答助手，两者共用原件核对与展开逻辑。
共享文件与[八文件包](../serve-prompt-bindings-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/c5a82f69ef59634a92039a6aca1d7d495bcafa0bfa8eaa94e6c466b54798cede/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 2,520 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-prompt-bindings-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。涉及模板绑定的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit fedec3ee2ed618b8fe6c9f34daad80c41cb929ce --tool-followup --check build/clients/6c1906f5a532d97896139f048c526967aa164f12394e53d25a58fe80521dff61/q4t-responses-tool-followup.tar.gz
```
