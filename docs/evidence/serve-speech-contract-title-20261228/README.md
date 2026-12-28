# 项目标题和引用 · 16 文件独立包

[#1684](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1684) · [字段合同](../../SDK_METHOD_COMPATIBILITY.md#核对-responses-语音请求与中断) · [文件清单](readback.json) · [L1 回执](change-validation.json)

从可信检出生成独立包，核实收到的归档。解包到新的应用目录后再用[逐文件检查](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)核实实际文件。
本包源码为 `aa6364743b495056a40be670ceb6e632075f1468`，不替换设备程序。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/3194ad8f22af062efc412b22724661d71bf1576bf1d9bea94a93eebba638bb9b/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-speech-contract-title-20261228/verify.py
```

使用[前版](../serve-stream-options-title-20261228/README.md)时，应用须在恢复前自行核实语音选项、事件归属、音频边界与转录。
保留签发时的整个包、操作键和断点，不能把不同版本的文件拼成一个包。回退可用以下命令。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 59043dfc546f94a126700030d37f8bc607ea9c3b --project-title --build
python3 -IB tools/ci/client_handoff.py --source-commit 59043dfc546f94a126700030d37f8bc607ea9c3b --project-title --check build/clients/fbbdcba54baee65ccbcfd1e0d581efbdaadf2e8d9b0926fe257a0fdc8caca08c/q4t-responses-project-title.tar.gz
```

本包解压后的读取器用六版 SDK 在内存传输中复核 1,440 项[项目工具查回](../serve-response-local-target-20261223/README.md)，
[结果](project.json.gz)与前版逐项一致。两种语言的 Responses 读取器与[单轮包](../serve-speech-contract-20261228/README.md)逐字节相同。
原请求及语音的新旧对照在单轮包运行。rev798 不内置客户端。已签发的旧任务仍须使用原版本。
