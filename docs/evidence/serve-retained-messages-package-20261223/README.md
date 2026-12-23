# 核对历史消息的续答包

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对独立保留的历史消息) · [项目标题验证](../serve-retained-messages-20261223/README.md) · [十文件清单](readback.json)

[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/2b3935feaefb9c54d5155a9a1fbf4fb77562517a)为 `2b3935feaefb9c54d5155a9a1fbf4fb77562517a`。
SHA-256 为 `acca63e252250b256621d5533dbe18fe74929a948f505fe3ddfb7ed64780cb68`。
与[前包](../serve-submitted-messages-package-20261223/README.md)相比，更新 Python 和 Node 的共享读取器，续答也使用这两个入口。
共享文件与[八文件包](../serve-retained-messages-reader-20261223/README.md)一致。两包分别解压，保留原目录和声明文件。

从含本登记的可信检出核对。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/acca63e252250b256621d5533dbe18fe74929a948f505fe3ddfb7ed64780cb68/q4t-responses-tool-followup.tar.gz
```

[验证程序](verify.py)核对交付身份。需要在项目独占租约内复跑时，依次追加归档路径、SDK 路径表和 TypeScript 的 `bin/tsc`。
六版 SDK 的 4,840 项与源码逐项一致，TypeScript 严格检查通过。隔离验证另取同版示例及其依赖。也可直接选择[十六文件包](../serve-retained-messages-title-20261223/README.md)。
两个包均未替换设备服务。

回退时从含上一登记的可信检出核对。需要核对引用或继承材料时保留新版和原件。
保留旧断点的签发包。遇到不兼容的断点时按已知响应 ID 重新核实，避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 329a0415a168ffa71598f218c66eea2d1ff1d56c --tool-followup --check build/clients/012c73ad0e8a3b17c0d6e4314a96e8c721b483051db9b574948d64aa35ccdef6/q4t-responses-tool-followup.tar.gz
```
