# 工具续答 · 10 文件独立包

[#1684](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1684) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-语音请求与中断) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `cb164bae5df24646e46a19066a7b6edc9300fd21`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/f13ed60bc591440cd419e8649215746237614f1dd162d07c7285e8d6f787b026/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-speech-contract-followup-20261228/verify.py
```

使用[前版](../serve-stream-options-followup-20261228/README.md)时，应用须在恢复前自行核实语音选项、事件归属、音频边界与转录。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 59043dfc546f94a126700030d37f8bc607ea9c3b --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 59043dfc546f94a126700030d37f8bc607ea9c3b --tool-followup --check build/clients/894b30676add25c2beea6c4b611bcc0fdadab7514404bd9dc57edf0a0d02c75b/q4t-responses-tool-followup.tar.gz
```

本包解压后的读取器用六版 SDK 在内存传输中复核 1,440 项[项目工具查回](../serve-response-local-target-20261223/README.md)，
[结果](project.json.gz)与前版逐项一致。两种语言的 Responses 读取器与[单轮包](../serve-speech-contract-20261228/README.md)逐字节相同。
原请求及语音的新旧对照在单轮包运行。rev798 不内置客户端。已签发的旧任务仍须使用原版本。
