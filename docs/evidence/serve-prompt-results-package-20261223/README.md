# 核对注册提示中已结算调用的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包) · [任务与原件](../serve-prompt-results-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/fc2527d72198cf5f4225b6a1c8234a70e3349499)为 `fc2527d72198cf5f4225b6a1c8234a70e3349499`。
SHA-256 为 `17d67b7f78f97d881e09c4cdd20025beb7c98a615ff9f6fe6c9c390b366743b8`。
对比[上一包](../serve-prompt-search-package-20261223/README.md)，更新 `tool_input_recovery`、`write_client` 的 Python、Node 实现及 `stream_client` 的 Python、Node 和类型声明。
共享文件与[八文件包](../serve-registered-result-reader-20261223/README.md)一致。两套包分别解压，保留原目录和类型声明。

在包含本登记的可信检出中执行以下命令。验包成功再取文件。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/17d67b7f78f97d881e09c4cdd20025beb7c98a615ff9f6fe6c9c390b366743b8/q4t-responses-tool-followup.tar.gz
```

已从原始提交重建并对照归档字节。独立目录下六版 SDK 的 14,800 项与源码逐项一致，TypeScript 严格检查通过。
用 `python3 -IB docs/evidence/serve-prompt-results-package-20261223/verify.py` 检查清单。
若需在项目独占租约内复跑，依次追加包路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
服务端未切换，未在设备登记独立包。项目标题的业务示例仍用同版完整源码。

回退时从包含上一登记的可信提交读取。上一版可核对两轮模板消息、概率、声明及配对的搜索历史。
依赖模板中已完成调用的任务保留本版、两轮原件和原版本选择。原有检查点保留签发包。注册版的断点若有冲突，按已知 ID 在新版重新核实全部输入。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit fb18d56149258950a71c705ba0312d7993e008c4 --tool-followup --check build/clients/59d54384b840eda4549aa8935cfeb20eebf1b4513368782fe4bd74b02b283211/q4t-responses-tool-followup.tar.gz
```
