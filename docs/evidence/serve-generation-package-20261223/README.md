# 按注册提示核对生成设置的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示的生成设置) · [项目标题验证](../serve-registered-generation-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/ae24f9282ce51da776eaaafd663bb90f5ca7abda)为 `ae24f9282ce51da776eaaafd663bb90f5ca7abda`。
SHA-256 为 `8c17cba27ca990522f1a1ede3f49a2073b2fef3e7ba1fd03bd214e36a70f78fd`。
与[前包](../serve-registered-text-package-20261223/README.md)相比，变更了 Responses 读取器和类型声明。
共享文件与[八文件包](../serve-generation-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/8c17cba27ca990522f1a1ede3f49a2073b2fef3e7ba1fd03bd214e36a70f78fd/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 3,640 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。项目标题示例仍用同版完整源码。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。上一版能核实模板输出格式，涉及生成设置的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 5de925a8670a65ec24c67bf7e8aa5fa042883134 --tool-followup --check build/clients/45ceaf76d80ac6537dd8971051368dc95334c6692201558d9cc74618a7e37aa4/q4t-responses-tool-followup.tar.gz
```
