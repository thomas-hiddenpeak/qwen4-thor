# 工具续答 · 10 文件独立包

[#1678](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1678) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-图像上下文) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `f93315fc46a8c391fe341add6fca4bf9c5282352`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/55a5dd7f8acc4efa1ec95ddba02c1c0b8a39cf61c7a48257234ce1d9e48b40d1/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-image-policy-followup-20261228/verify.py
```

使用[前版](../serve-history-contract-followup-20261228/README.md)时，应用须在恢复前自行核实图像策略和最后确认的快照。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 179972ed64b733cc35d736cf3302e34c18822be4 --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 179972ed64b733cc35d736cf3302e34c18822be4 --tool-followup --check build/clients/d03d28a299b7a68dad3768c9dffacef44ad134ea99ac8635fa2162f3e62fdf6f/q4t-responses-tool-followup.tar.gz
```

本包解压后的读取器用六版 SDK 在内存传输中复核 1,440 项[项目工具查回](../serve-response-local-target-20261223/README.md)，
[结果](project.json.gz)与已验记录逐项一致。两种语言的 Responses 读取器与[单轮包](../serve-image-policy-20261228/README.md)逐字节相同。
图像策略和空值的新旧对照在单轮包运行。rev798 不内置客户端。已签发的旧任务仍须使用原版本。
