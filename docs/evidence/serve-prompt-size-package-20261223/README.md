# 核对注册提示大小的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示的大小) · [项目标题验证](../serve-prompt-size-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/4bfe3719eb539def37313127f2f37ac768628756)为 `4bfe3719eb539def37313127f2f37ac768628756`。
SHA-256 为 `6c1906f5a532d97896139f048c526967aa164f12394e53d25a58fe80521dff61`。
与[前包](../serve-prompt-function-schema-package-20261223/README.md)相比，仅变更了 Python、Node 两个 Responses 单轮读取器，续答调用相同入口。
共享文件与[八文件包](../serve-prompt-size-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/6c1906f5a532d97896139f048c526967aa164f12394e53d25a58fe80521dff61/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 1,440 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-prompt-size-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。涉及注册提示大小的任务须保留新版及原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit c614bd220ace68d15281dfd0c7494b6e85f61c08 --tool-followup --check build/clients/388c46563f8b9f0925e791ef72e05af088724689e7d0de9e575787adbccf8451/q4t-responses-tool-followup.tar.gz
```
