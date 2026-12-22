# 核对注册提示中已结算客户端动作的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#读取注册提示中已结算的客户端动作) · [文件清单](readback.json) · [续答包](../serve-registered-action-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/502f743160efb8dc60c63dff19d32d40a1d70f0dc18c4cdf531af290889b34fb/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-registered-action-reader-20261223/verify.py
```

SHA-256 为 `502f743160efb8dc60c63dff19d32d40a1d70f0dc18c4cdf531af290889b34fb`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-history-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 35 项、Node 34 项覆盖原机记录、客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务程序和设备登记保持原样。

回退时从含旧登记的可信检出核对。前包不能完整核对客户端动作历史中的工具约束。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 21fd3aada52ec8253f206683b8ce528ef89101f5 --check build/clients/220fb8f1688c17bf9df495d43914d5405544033e342bb841dedbe816585e5d88/q4t-chat-responses-handoff.tar.gz
```
