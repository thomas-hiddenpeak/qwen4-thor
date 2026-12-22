# 分别核对注册提示版本的工具续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包) · [任务与原件](../serve-followup-prompt-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/7c311cb69007aa51dc705c23bf0369a17c9c0f38)为 `7c311cb69007aa51dc705c23bf0369a17c9c0f38`。
SHA-256 为 `8818a1a49752d3d6731d831f50ac39e92d19b08d2a1d2687fff4a55e6285504e`。
对比[上一包](../serve-followup-resume-package-20261223/README.md)，仅更新 `tool_input_recovery` 的 Python、Node 和声明文件。
共享文件与[八文件包](../serve-chat-page-snapshot-20261223/README.md)一致。两套包分别解压，保留原目录和类型声明。

在包含本登记的可信检出中执行以下命令。验包成功再取文件。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/8818a1a49752d3d6731d831f50ac39e92d19b08d2a1d2687fff4a55e6285504e/q4t-responses-tool-followup.tar.gz
```

已从原始提交重建并对照归档字节。独立目录下六版 SDK 的 3,120 项与源码逐项一致，TypeScript 严格检查通过。
用 `python3 -IB docs/evidence/serve-followup-prompt-package-20261223/verify.py` 检查清单。
若需在项目独占租约内复跑，依次追加包路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
服务端未切换，未在设备登记独立包。项目标题的业务示例仍用同版完整源码。

回退时从包含上一登记的可信提交读取。上一版可按已知 ID、原键或断点只读查回，无法同时核对两轮注册提示。
使用注册提示的任务保留本版、原件及原版本选择。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 75e4d739e89741ad3ba35d66a4921fdaf2c45fad --tool-followup --check build/clients/9591ab110a2c8fe2fc1af07166376b9bad5cdc09d707fdf73184bfb6ea1d8d8f/q4t-responses-tool-followup.tar.gz
```
