# 核对注册提示中条目引用的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包) · [任务与原件](../serve-prompt-references-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/1384a45fb5cfabaa83281d1044266045d8f85673)为 `1384a45fb5cfabaa83281d1044266045d8f85673`。
SHA-256 为 `8ae8d6bb5cdf014232cf36d3ec07dfe8195dd18b340c07c19708d15e990b48f2`。
对比[上一包](../serve-prompt-results-package-20261223/README.md)，更新 `tool_input_recovery` 和 `stream_client` 的 Python、Node 实现和类型声明。
共享文件与[八文件包](../serve-registered-reference-reader-20261223/README.md)一致。两套包分别解压，保留原目录和类型声明。

在包含本登记的可信检出中执行以下命令。验包成功再取文件。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/8ae8d6bb5cdf014232cf36d3ec07dfe8195dd18b340c07c19708d15e990b48f2/q4t-responses-tool-followup.tar.gz
```

已从原始提交重建并对照归档字节。独立目录下六版 SDK 的 10,400 项与源码逐项一致，TypeScript 严格检查通过。
用 `python3 -IB docs/evidence/serve-prompt-references-package-20261223/verify.py` 检查清单。
若需在项目独占租约内复跑，依次追加包路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
服务端未切换，未在设备登记独立包。项目标题的业务示例仍用同版完整源码。

回退时从包含上一登记的可信提交读取。上一版可核对两轮模板消息、概率、声明、搜索及已完成的直接调用。
依赖模板引用的任务保留本版、两轮原件和原版本选择。原有检查点保留签发包。注册版的断点若有冲突，按已知 ID 在新版重新核实全部输入。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit c14258be2d96fae2e96dbedea9016acf1660274f --tool-followup --check build/clients/17d67b7f78f97d881e09c4cdd20025beb7c98a615ff9f6fe6c9c390b366743b8/q4t-responses-tool-followup.tar.gz
```
