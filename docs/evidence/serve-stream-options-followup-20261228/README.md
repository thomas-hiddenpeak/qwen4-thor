# 工具续答 · 10 文件独立包

[#1680](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1680) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-原请求和续流参数) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `99c68c03b4557b3cbc13e1fced1ceeaece067526`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/894b30676add25c2beea6c4b611bcc0fdadab7514404bd9dc57edf0a0d02c75b/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-stream-options-followup-20261228/verify.py
```

使用[前版](../serve-image-policy-followup-20261228/README.md)时，应用须在恢复前自行核实流式选项、超时、种子及成对的取消字段。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 83fe72dbe32be2d603e01de59965a5c32f7c41e9 --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 83fe72dbe32be2d603e01de59965a5c32f7c41e9 --tool-followup --check build/clients/4be715a0007c457137c8125a7ec5222df28b8fd422e4bee06240069574c3419e/q4t-responses-tool-followup.tar.gz
```

本包解压后的读取器用六版 SDK 在内存传输中复核 1,440 项[项目工具查回](../serve-response-local-target-20261223/README.md)，
[结果](project.json.gz)仅 60 次发出的续流 GET 补回 `include_obfuscation=false`，结果和游标不变。两种语言的 Responses 读取器与[单轮包](../serve-stream-options-20261228/README.md)逐字节相同。
原请求控制字段的新旧对照在单轮包运行。rev798 不内置客户端。已签发的旧任务仍须使用原版本。
