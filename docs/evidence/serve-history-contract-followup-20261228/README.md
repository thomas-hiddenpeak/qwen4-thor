# 工具续答 · 10 文件独立包

[#1676](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1676) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-工具结果中的媒体) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `d24599232a08d1813b54dc624612ac1f00ddedb1`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/390048b170874d8ca6ee8fda8e2c41de7e90b8776d5eb479c174613e9ccb4c58/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-history-contract-followup-20261228/verify.py
```

使用[前版](../serve-result-media-followup-20261228/README.md)时，应用须在恢复前自行核实历史与回包里的工具结果来源。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 162bd7a13ecf07cf627508a324368e0298047c66 --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 162bd7a13ecf07cf627508a324368e0298047c66 --tool-followup --check build/clients/692b47c0f65dc97fe59aa8aad744fdf0697958ef647204235f654e28eb276ac6/q4t-responses-tool-followup.tar.gz
```

本包解压后的读取器用六版 SDK 在内存传输中复核 1,440 项[项目工具查回](../serve-response-local-target-20261223/README.md)，
[结果](project.json.gz)与已验记录逐项一致。两种语言的 Responses 读取器与[单轮包](../serve-history-contract-20261228/README.md)逐字节相同。
工具结果的来源和空值的新旧对照在单轮包运行。rev798 不内置客户端。已签发的旧任务仍须使用原版本。
