# 按注册提示核对审核与预热的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示的审核与预热) · [项目标题验证](../serve-registered-moderation-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/d108630ea77588b960d3c6475dca8eb719cb2987)为 `d108630ea77588b960d3c6475dca8eb719cb2987`。
SHA-256 为 `533495eee7e9aba914329e075d5ac499888532f9164832816a758e41471a7950`。
与[前包](../serve-generation-package-20261223/README.md)相比，变更了 Responses 读取器和类型声明。
共享文件与[八文件包](../serve-policy-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/533495eee7e9aba914329e075d5ac499888532f9164832816a758e41471a7950/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 3,400 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。项目标题示例仍用同版完整源码。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。上一版能核实模板生成设置，涉及审核与预热的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 2e227f14a67ec0c06a59e3f9dd49279ce7b028ea --tool-followup --check build/clients/8c17cba27ca990522f1a1ede3f49a2073b2fef3e7ba1fd03bd214e36a70f78fd/q4t-responses-tool-followup.tar.gz
```
