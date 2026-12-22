# 按注册提示核对审核与预热的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示的审核与预热) · [文件清单](readback.json) · [续答包](../serve-policy-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/aec856b028cbe2d223e0139bffe323037df12e0255fd181eb3d7a4127ab54f0f/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-policy-reader-20261223/verify.py
```

SHA-256 为 `aec856b028cbe2d223e0139bffe323037df12e0255fd181eb3d7a4127ab54f0f`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-generation-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 24 项、Node 23 项覆盖原机审核记录、注册模板、断点、取消与工具声明。Chat 文件未变。服务程序和设备登记保持原样。

回退时从含旧登记的可信检出核对。前包不能完整核对继承的审核与预热。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 2e227f14a67ec0c06a59e3f9dd49279ce7b028ea --check build/clients/7f980d9102b4067ef9701713ab5fb15322b78a7225a706e5990791ef3d9b9286/q4t-chat-responses-handoff.tar.gz
```
