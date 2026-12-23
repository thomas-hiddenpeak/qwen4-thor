# 核对原请求的工具选择的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对原请求的工具选择) · [项目标题验证](../serve-tool-choice-recovery-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/cba43cb28c37928a3409364f312d46f5ef6e58b5)为 `cba43cb28c37928a3409364f312d46f5ef6e58b5`。
SHA-256 为 `16ffdb9648e305d7f8d75dccb250cde4e1407675ce9c4b8a4c245b8eca97f448`。
与[前包](../serve-agent-tool-names-package-20261223/README.md)相比，更新 Python 和 Node 的共享读取器与续答助手。
共享文件与[八文件包](../serve-tool-choice-recovery-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/16ffdb9648e305d7f8d75dccb250cde4e1407675ce9c4b8a4c245b8eca97f448/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 6,120 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-tool-choice-recovery-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。依赖工具选择校验的任务保留新版与完整目录。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 5e8e3e1730e3f43b025b93223b7786f4953f17be --tool-followup --check build/clients/a069c94053f363293810924bf212653dba03584ff5bb0d474a3048713adba244/q4t-responses-tool-followup.tar.gz
```
