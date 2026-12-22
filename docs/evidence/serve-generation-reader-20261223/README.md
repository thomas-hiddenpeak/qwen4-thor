# 按注册提示核对生成设置的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示的生成设置) · [文件清单](readback.json) · [续答包](../serve-generation-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/90218119e3e5374b643c0ff848c67afb94a5894c94ceefa3327be43d1f9b9d18/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-generation-reader-20261223/verify.py
```

SHA-256 为 `90218119e3e5374b643c0ff848c67afb94a5894c94ceefa3327be43d1f9b9d18`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-registered-text-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 20 项、Node 19 项覆盖注册模板、断点、取消与工具声明。Chat 文件未变。服务程序和设备登记保持原样。

回退时从含旧登记的可信检出核对。前包不能完整核对继承的生成设置。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 5de925a8670a65ec24c67bf7e8aa5fa042883134 --check build/clients/552b9b9ff6065693960f242c5cd24bbb9876f92c12345effc957240a64dd40d5/q4t-chat-responses-handoff.tar.gz
```
