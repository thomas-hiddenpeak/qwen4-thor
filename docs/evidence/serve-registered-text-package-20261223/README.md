# 核对继承格式与标题的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包) · [任务与原件](../serve-verified-project-title-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/4e217c9734c9e91ec7578ced037fc8e9eba1755d)为 `4e217c9734c9e91ec7578ced037fc8e9eba1755d`。
SHA-256 为 `45ceaf76d80ac6537dd8971051368dc95334c669b0d072b0502570f186638bb2`。
对比[上一包](../serve-result-originals-package-20261223/README.md)，更新 `stream_client` 的 Python、Node 实现和类型声明。
共享文件与[八文件包](../serve-registered-text-reader-20261223/README.md)一致。两套包分别解压，保留原目录和类型声明。

在包含本登记的可信检出中执行以下命令。验包成功再取文件。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/45ceaf76d80ac6537dd8971051368dc95334c669b0d072b0502570f186638bb2/q4t-responses-tool-followup.tar.gz
```

已从原始提交重建并对照归档字节。独立目录下六版 SDK 的 3,120 项与源码逐项一致，TypeScript 严格检查通过。
用 `python3 -IB docs/evidence/serve-registered-text-package-20261223/verify.py` 检查清单。
若需在项目独占租约内复跑，依次追加包路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
服务端未切换，未在设备登记独立包。项目标题的业务示例仍用同版完整源码。隔离验证另取同版示例和依赖，十文件包本身不含示例。

回退时从包含上一登记的可信提交读取。上一版可核对两轮模板消息、概率、声明、搜索、已完成的直接调用、条目引用及已有函数结果目标。
按注册提示继承输出设置的任务保留本版、两轮原件和原版本选择。原有检查点保留签发包。注册版的断点若有冲突，按已知 ID 在新版重新核实全部输入。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 79c4e62d813caf9fdbdcc39443f33e2e7c9eaf2d --tool-followup --check build/clients/8fea4b740a84167af3fea8b90a9b5dbb569aceb697e8f8246749f1232af1ffe4/q4t-responses-tool-followup.tar.gz
```
