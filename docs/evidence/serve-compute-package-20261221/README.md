# 服务包中的 Responses 压缩客户端

[#1209](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1209) · A12、Q02、Q03 · L2 主机验证 · [核对与使用](../../SERVE_ACCESS.md#核对随包的-responses-客户端)

## 何时可以使用

新打包工具为启用压缩的引擎登记 `response_sdk_readers_version` 为 2。客户端的四个 Python 文件和三组 Node 模块及类型声明共十个文件。
原文读取器可以由终态清单提供，或在仅启用压缩时列入压缩清单。保留的历史可带工具结果，程序类型也随包提供。
分发类型与开放服务能力分开。只改变客户端清单，缺件时 `verify-clients` 拒绝这份客户端，服务仍能独立核对引擎。

[已登记设备](thor.json)仍为 rev794。主备清单各 13 项历史客户端文件分别通过核验，均缺少新版单次发送模块。
目前请从同一提交取[完整源码助手](../serve-compute-selectors-20261221/README.md)。回退至 `e9000cb0e` 的打包工具时也按此操作。
保留已经签发的包和原配套命令。切换前还需在下一次综合发行的主备包上分别检查。

## 实际覆盖

在本机 Thor 使用[打包驱动](device.py)调用项目的 `prepare`、`verify` 与 `verify_response_readers`。沿用
[主机测试](../../../tools/serve_service/test_service.py)的临时引擎和模型元数据夹具，复制真实的随包程序与客户端文件。
测试从未运行夹具二进制，没有调用模型、HTTP 服务、登记或换包操作。真实主备包与 13 份客户和恢复状态仅做只读核对。

| 隔离包 | 原清单 | 初版 | 最终 |
|---|---|---|---|
| 压缩、程序与流式 | 5 件，缺写助手和 Node 压缩入口 | 10 件，回放通过 | 10 件，回放通过 |
| 仅压缩 | 1 件，Python 先缺窗口读取器，Node 缺入口 | 9 件，可导入。Python 2.8.1 拒绝 8 份正常窗口 | 10 件，回放通过 |

* [清单对照](layouts.json)按版本保留首次打包和重封装的摘要。首次探针以为两个包都先缺写助手，实际第二个包先缺原文读取器。按各自首个缺件复核。
* [单文件对照](control.json)只增加 `program_client.py`。仅压缩的 8 份差异归零，涵盖最早的 Python SDK 同步与异步、两种路径和两种历史选择。
* [两份隔离包](clients.py)分别从重封装的客户端目录重放[六版 SDK 样本](../serve-compute-selectors-20261221/observed.json.gz)，包括丢包、拒绝和损坏回包。
  每份 2,520 次内存传输的规范 JSON 与上轮记录逐字节一致。两版 Node SDK 在两份目录的严格类型检查均通过。[结果](sdk.json)
* [随包命令](legacy.py)核对新版两个包，并用新逻辑重封装旧清单。[实际输出](cli.json)保持每份清单对应的文件集合和摘要。
  [23 项打包测试](units.txt)和[清单检查](inventory.json)通过，后者含 41 项变异检查。

```bash
python3 -IB docs/evidence/serve-compute-package-20261221/verify.py
python3 -B -m unittest tools.serve_service.test_service.PackageTests
python3 -IB tools/serve_audit/check_inventory.py --self-check
```

历史文件与本轮源码由[变更回执](change-validation.json)关联。隔离包是客户端分发测试，正式发行仍按原流程核验引擎和回退包。
