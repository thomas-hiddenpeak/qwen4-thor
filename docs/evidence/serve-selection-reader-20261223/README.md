# 按注册提示核对缓存、压缩与访问设置的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示的缓存压缩与访问设置) · [文件清单](readback.json) · [续答包](../serve-selection-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/0e3ad72b8f81495a919759d46389c65b8afc446b6a57996d78b92d54cbbb02e4/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-selection-reader-20261223/verify.py
```

SHA-256 为 `0e3ad72b8f81495a919759d46389c65b8afc446b6a57996d78b92d54cbbb02e4`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-policy-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 28 项、Node 27 项覆盖原机访问、缓存及压缩记录、注册模板、断点、取消与工具声明。Chat 文件未变。服务程序和设备登记保持原样。

回退时从含旧登记的可信检出核对。前包不能完整核对继承的缓存、压缩与访问设置。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit c5ee9ce064c31eb6a9fc871044bf667ccf2fdd73 --check build/clients/89a99d0368cdf471ad9a5194627d676c6bf72fd6b904e598d68bff2adce88117/q4t-chat-responses-handoff.tar.gz
```
