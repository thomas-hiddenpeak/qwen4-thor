# 项目标题和引用 · 16 文件独立包

[#1485](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1485) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-用户标识与风格) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `9781c2fc966e7b343c4e6f636c9ac6ab9e01fc2a`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/16040a13be306c8f25446f551ddd0e836ea3fa5df07d411b73ae79d7902f5a16/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-response-echo-title-20261228/verify.py
```

使用[前版](../serve-response-local-target-title-20261223/README.md)时，应用须先按原请求自行核实三项回显。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0196a949c87e61996c3209254ce0f9e0a0a0aff7 --project-title --build
python3 -IB tools/ci/client_handoff.py --source-commit 0196a949c87e61996c3209254ce0f9e0a0a0aff7 --project-title --check build/clients/276e1c1e30234a977514e508baf94ae1463e6bc9072f32cd0d52c051310fceff/q4t-responses-project-title.tar.gz
```

本包解压后的读取器用六版 SDK 在内存传输中复核 1,440 项[项目工具查回](../serve-response-local-target-20261223/README.md)，
[结果](project.json.gz)与已验记录逐项一致。两种语言的 Responses 读取器与[单轮包](../serve-response-echo-20261228/README.md)逐字节相同。
三项回显的新旧对照在单轮包运行。rev798 不内置客户端。已签发的旧任务仍须使用原版本。

相对前版另同步了 Python Chat 的[国际化标签修正](../native-idna-20261224/README.md)。
项目标题用例分别检查相符、冲突情形。即使审批、标题和引用均正确，也须核对原请求的标识和风格。
