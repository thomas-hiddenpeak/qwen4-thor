# 从检查点续读的工具续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包) · [任务与原件](../serve-followup-resume-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/89f5c303ff7316d967984a09895c62bd223d9978)为 `89f5c303ff7316d967984a09895c62bd223d9978`。
SHA-256 为 `9591ab110a2c8fe2fc1af07166376b9bad5cdc09d707fdf73184bfb6ea1d8d8f`。
对比[上一包](../serve-sdk-project-package-20261222/README.md)，仅更新 `tool_input_recovery` 的 Python、Node 和声明文件。
共享文件与[八文件包](../serve-chat-page-snapshot-20261223/README.md)一致。两套包分别解压，保留原目录和类型声明。

在包含本登记的可信检出中执行以下命令。验包成功再取文件。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/9591ab110a2c8fe2fc1af07166376b9bad5cdc09d707fdf73184bfb6ea1d8d8f/q4t-responses-tool-followup.tar.gz
```

已从原始提交重建并对照归档字节。独立目录下六版 SDK 的 1,480 项与源码逐项一致，TypeScript 严格检查通过。
用 `python3 -IB docs/evidence/serve-followup-resume-package-20261223/verify.py` 检查清单。
若需在项目独占租约内复跑，依次追加包路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
服务端未切换，未在设备登记独立包。项目标题的业务示例仍用同版完整源码。

回退时从包含上一登记的可信提交读取。只核对已知 ID 或按原键只查，保留原件。
上一版不支持组合续读和多代理选择，相关任务用本版继续。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit c1c6eeb1730f9fd785e549ff0aee63add9fd43ec --tool-followup --check build/clients/6577fea7b4dbd209c2dc58d971167ed16b5a3a626e24f9ad636c1f0a64a4d711/q4t-responses-tool-followup.tar.gz
```
