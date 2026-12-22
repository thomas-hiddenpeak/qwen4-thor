# 核对注册提示工具来源的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包) · [任务与原件](../serve-prompt-declarations-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/8ff90082fa99723d65c2e76b1ff6f48ef976c187)为 `8ff90082fa99723d65c2e76b1ff6f48ef976c187`。
SHA-256 为 `e6b912c27b3d9c5f2f3134af23d87d4994fa535774408fcf0a09b07c84a0108b`。
对比[上一包](../serve-followup-prompt-package-20261223/README.md)，仅更新 `tool_input_recovery` 的 Python 与 Node 实现，声明未变。
共享文件与[八文件包](../serve-chat-page-snapshot-20261223/README.md)一致。两套包分别解压，保留原目录和类型声明。

在包含本登记的可信检出中执行以下命令。验包成功再取文件。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/e6b912c27b3d9c5f2f3134af23d87d4994fa535774408fcf0a09b07c84a0108b/q4t-responses-tool-followup.tar.gz
```

已从原始提交重建并对照归档字节。独立目录下六版 SDK 的 2,720 项与源码逐项一致，TypeScript 严格检查通过。
用 `python3 -IB docs/evidence/serve-prompt-declarations-package-20261223/verify.py` 检查清单。
若需在项目独占租约内复跑，依次追加包路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
服务端未切换，未在设备登记独立包。项目标题的业务示例仍用同版完整源码。

回退时从包含上一登记的可信提交读取。上一版可核对两轮模板消息和概率。
依赖模板工具声明的任务保留本版、两轮原件和原版本选择。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0a087a83ba183027262b6bfce6fb568ef71d035b --tool-followup --check build/clients/a2940138d61d764a9a27303779f684f6e3f871ae1a97260e3f79802be15cc0fc/q4t-responses-tool-followup.tar.gz
```
