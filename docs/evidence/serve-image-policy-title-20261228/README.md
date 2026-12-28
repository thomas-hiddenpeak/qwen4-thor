# 项目标题和引用 · 16 文件独立包

[#1678](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1678) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-图像上下文) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `f80fa1b6a127c0fbf051e831ab21b9ac5507542d`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/50e798963b5c9ba66c0da13d027eb70a4a98fa9963454ec322442e8b415d0ae7/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-image-policy-title-20261228/verify.py
```

使用[前版](../serve-history-contract-title-20261228/README.md)时，应用须在恢复前自行核实图像策略和最后确认的快照。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 179972ed64b733cc35d736cf3302e34c18822be4 --project-title --build
python3 -IB tools/ci/client_handoff.py --source-commit 179972ed64b733cc35d736cf3302e34c18822be4 --project-title --check build/clients/df148b1f3414a80ef710e0b19217c7578e57042a40dfd1142592dc1ca5accd9b/q4t-responses-project-title.tar.gz
```

本包解压后的读取器用六版 SDK 在内存传输中复核 1,440 项[项目工具查回](../serve-response-local-target-20261223/README.md)，
[结果](project.json.gz)与已验记录逐项一致。两种语言的 Responses 读取器与[单轮包](../serve-image-policy-20261228/README.md)逐字节相同。
图像策略和空值的新旧对照在单轮包运行。rev798 不内置客户端。已签发的旧任务仍须使用原版本。
