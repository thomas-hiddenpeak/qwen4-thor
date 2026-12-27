# 工具续答 · 10 文件独立包

[#1485](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1485) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-用户标识与风格) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `9781c2fc966e7b343c4e6f636c9ac6ab9e01fc2a`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/f09aa99d7a181e4a4770e69d0a3adafd5f85cac746fbef7c2af1166946684b62/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-response-echo-followup-20261228/verify.py
```

使用[前版](../serve-response-local-target-package-20261223/README.md)时，应用须先按原请求自行核实三项回显。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0196a949c87e61996c3209254ce0f9e0a0a0aff7 --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 0196a949c87e61996c3209254ce0f9e0a0a0aff7 --tool-followup --check build/clients/d5beaabde59afad4f5c7a7adea0ed81973fe2c8174937778a9f69bd5e9f28f75/q4t-responses-tool-followup.tar.gz
```

本包解压后的读取器用六版 SDK 在内存传输中复核 1,440 项[项目工具查回](../serve-response-local-target-20261223/README.md)，
[结果](project.json.gz)与已验记录逐项一致。两种语言的 Responses 读取器与[单轮包](../serve-response-echo-20261228/README.md)逐字节相同。
三项回显的新旧对照在单轮包运行。rev798 不内置客户端。已签发的旧任务仍须使用原版本。
