# 保留注册提示中推理与压缩历史的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#保留注册提示中的推理与压缩历史) · [项目标题验证](../serve-registered-history-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/288d342a7a68609080130b7cd495041b954dfd82)为 `288d342a7a68609080130b7cd495041b954dfd82`。
SHA-256 为 `0fa4d56f17929a19912737b6e6a376a1c3f784b8fe50dc0bc12ca08a8f8137dd`。
与[前包](../serve-selection-package-20261223/README.md)相比，变更了 Responses 单轮读取器、工具续答读取器及其类型声明。
共享文件与[八文件包](../serve-history-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/0fa4d56f17929a19912737b6e6a376a1c3f784b8fe50dc0bc12ca08a8f8137dd/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 3,080 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。项目标题示例仍用同版完整源码。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。上一版能核实缓存、压缩与访问设置，涉及混合历史的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit f2d0450abde6d1914c87c543a9a6f595362d8ab2 --tool-followup --check build/clients/17aa71981337d6c551e964bd237ead1f294e4550576c3e80d9a105c6a6d6554b/q4t-responses-tool-followup.tar.gz
```
