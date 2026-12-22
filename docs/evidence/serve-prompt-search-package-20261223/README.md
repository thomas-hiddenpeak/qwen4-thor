# 核对注册提示搜索历史的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包) · [任务与原件](../serve-prompt-search-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/6f296dfa1ff36b0142dd2a62e26ecd18b4e9c344)为 `6f296dfa1ff36b0142dd2a62e26ecd18b4e9c344`。
SHA-256 为 `cd944ee4a5d9fb95d344df30531ecd1c5684668147af325e0d1ebe37ef5f2ee4`。
对比[上一包](../serve-prompt-declarations-package-20261223/README.md)，更新 `tool_input_recovery` 的两份实现及 `stream_client` 的 Python、Node 和类型声明。
共享文件与[八文件包](../serve-registered-search-reader-20261223/README.md)一致。两套包分别解压，保留原目录和类型声明。

在包含本登记的可信检出中执行以下命令。验包成功再取文件。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/cd944ee4a5d9fb95d344df30531ecd1c5684668147af325e0d1ebe37ef5f2ee4/q4t-responses-tool-followup.tar.gz
```

已从原始提交重建并对照归档字节。独立目录下六版 SDK 的 3,680 项与源码逐项一致，TypeScript 严格检查通过。
用 `python3 -IB docs/evidence/serve-prompt-search-package-20261223/verify.py` 检查清单。
若需在项目独占租约内复跑，依次追加包路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
服务端未切换，未在设备登记独立包。项目标题的业务示例仍用同版完整源码。

回退时从包含上一登记的可信提交读取。上一版可核对两轮模板消息、概率及开发者追加的声明。
依赖模板搜索结果的任务保留本版、两轮原件和原版本选择。原有检查点保留签发包。注册版的断点若有冲突，按已知 ID 在新版重新核实全部输入。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit d9ffe72c29143bca319f65f5dc92368e3114f878 --tool-followup --check build/clients/602b8c89c7deea3824f784e0a3cb889e92c49eb5ef84f5864cb4bfb590f31097/q4t-responses-tool-followup.tar.gz
```
