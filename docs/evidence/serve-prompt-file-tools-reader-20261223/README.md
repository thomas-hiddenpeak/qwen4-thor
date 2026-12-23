# 核对注册文件检索的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的文件检索) · [文件清单](readback.json) · [续答包](../serve-prompt-file-tools-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/25d4d78abf870eb2647734dfba672be85d4dbd1db7f1393574afad4bd59b7926/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-prompt-file-tools-reader-20261223/verify.py
```

SHA-256 为 `25d4d78abf870eb2647734dfba672be85d4dbd1db7f1393574afad4bd59b7926`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-prompt-mcp-tools-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 59 项、Node 58 项覆盖注册文件检索、MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务源码已支持新入口，设备登记保持原样。

回退时从含旧登记的可信检出核对。前包的工具续答会误拒注册文件检索。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 81789289bdcf899df6cf3adb9acdb363e282925f --check build/clients/51d10a738185110a160be9ede859aefcab8d14c45c13afd2d2a9348c56f48a4c/q4t-chat-responses-handoff.tar.gz
```
