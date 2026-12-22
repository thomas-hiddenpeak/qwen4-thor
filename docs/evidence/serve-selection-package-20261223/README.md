# 按注册提示核对缓存、压缩与访问设置的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示的缓存压缩与访问设置) · [项目标题验证](../serve-registered-selection-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/e8b33a5467ac071d69ac767943408f37bfbb8d5e)为 `e8b33a5467ac071d69ac767943408f37bfbb8d5e`。
SHA-256 为 `17aa71981337d6c551e964bd237ead1f294e4550576c3e80d9a105c6a6d6554b`。
与[前包](../serve-policy-package-20261223/README.md)相比，变更了 Responses 读取器和类型声明。
共享文件与[八文件包](../serve-selection-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/17aa71981337d6c551e964bd237ead1f294e4550576c3e80d9a105c6a6d6554b/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 4,440 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。项目标题示例仍用同版完整源码。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。上一版能核实审核与预热，涉及缓存、压缩与访问设置的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit c5ee9ce064c31eb6a9fc871044bf667ccf2fdd73 --tool-followup --check build/clients/533495eee7e9aba914329e075d5ac499888532f9164832816a758e41471a7950/q4t-responses-tool-followup.tar.gz
```
