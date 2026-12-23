# 核对注册工具名称的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的工具名称和选择) · [文件清单](readback.json) · [续答包](../serve-prompt-catalog-tools-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/f2a793ad81649d0609567062732f71bfe237448e96d201147ff7ab7f89f61223/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-prompt-catalog-tools-reader-20261223/verify.py
```

SHA-256 为 `f2a793ad81649d0609567062732f71bfe237448e96d201147ff7ab7f89f61223`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-prompt-action-tools-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 76 项、Node 75 项覆盖注册工具名称、操作声明、代码解释器、网页搜索、文件检索、MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务源码已支持新入口，设备登记保持原样。

回退时从含旧登记的可信检出核对。前包可能漏过被实时选择覆盖的歧义名称或调用权限冲突。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 34e6248ec10849ef7897c722d582b1f139e400f3 --check build/clients/8b2e183368188371e138b2e2d164acb08174134f214ac887ae34f223cf3201b5/q4t-chat-responses-handoff.tar.gz
```
