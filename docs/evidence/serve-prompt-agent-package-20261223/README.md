# 核对注册提示中多代理专用历史的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对程序和多代理历史) · [项目标题验证](../serve-prompt-agent-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/81c730a353a49daf6f68f79771eb6c3e930a158e)为 `81c730a353a49daf6f68f79771eb6c3e930a158e`。
SHA-256 为 `6a8cadfdd554affb8b8be54ddb279424bc869c906cbd2d89c96864a0139da39b`。
与[前包](../serve-registered-program-package-20261223/README.md)相比，变更了 Responses 单轮读取器和两种读取器的类型声明。
共享文件与[八文件包](../serve-prompt-agent-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/6a8cadfdd554affb8b8be54ddb279424bc869c906cbd2d89c96864a0139da39b/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 2,080 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-prompt-agent-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。涉及注册提示中多代理专用历史的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit d2da047d524807fd3b8eb0c988bb24f7751a4b06 --tool-followup --check build/clients/83c4d4be9f01287f362d5975577225fd06dd080ab9cbedcc10a85359696154d0/q4t-responses-tool-followup.tar.gz
```
