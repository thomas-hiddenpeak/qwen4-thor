# 按原件核对已有函数结果的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包) · [任务与原件](../serve-result-originals-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/9d0dcbfb1b7fbff956fedaf4644027f94a4c72d5)为 `9d0dcbfb1b7fbff956fedaf4644027f94a4c72d5`。
SHA-256 为 `8fea4b740a84167af3fea8b90a9b5dbb569aceb697e8f8246749f1232af1ffe4`。
对比[上一包](../serve-prompt-references-package-20261223/README.md)，更新 `tool_input_recovery` 和 `stream_client` 的 Python、Node 实现和类型声明。
共享文件与[八文件包](../serve-registered-target-reader-20261223/README.md)一致。两套包分别解压，保留原目录和类型声明。

在包含本登记的可信检出中执行以下命令。验包成功再取文件。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/8fea4b740a84167af3fea8b90a9b5dbb569aceb697e8f8246749f1232af1ffe4/q4t-responses-tool-followup.tar.gz
```

已从原始提交重建并对照归档字节。独立目录下六版 SDK 的 13,840 项与源码逐项一致，TypeScript 严格检查通过。
用 `python3 -IB docs/evidence/serve-result-originals-package-20261223/verify.py` 检查清单。
若需在项目独占租约内复跑，依次追加包路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
服务端未切换，未在设备登记独立包。项目标题的业务示例仍用同版完整源码。

回退时从包含上一登记的可信提交读取。上一版可核对两轮模板消息、概率、声明、搜索、已完成的直接调用及条目引用。
按显式结果 ID 还原调用号的任务保留本版、两轮原件和原版本选择。原有检查点保留签发包。注册版的断点若有冲突，按已知 ID 在新版重新核实全部输入。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0a1aded73a2abeaee157660806fd2e6ea63c03e4 --tool-followup --check build/clients/4d54cf9f3d9f4be83329d623d24be4857203c1492fde5892fa1216606553ae6a/q4t-responses-tool-followup.tar.gz
```
