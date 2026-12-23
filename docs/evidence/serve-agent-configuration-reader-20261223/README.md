# 核对多代理配置的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对多代理配置和原查回选择) · [文件清单](readback.json) · [续答包](../serve-agent-configuration-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/cdef59d843bf0ee4ff1efabca56f475d8c7bfb24a085a534e3c92a8c01127ad2/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-agent-configuration-reader-20261223/verify.py
```

SHA-256 为 `cdef59d843bf0ee4ff1efabca56f475d8c7bfb24a085a534e3c92a8c01127ad2`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-retained-messages-reader-20261223/README.md)更新 Python、Node 两个 Responses 读取器，类型声明未变。
Python 88 项、Node 87 项覆盖多代理配置、工具名称、操作声明、代码解释器、网页搜索、文件检索、MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务和设备登记保持原样。

回退时从含旧登记的可信检出核对。前包在只有多代理配置的请求中可能使用错误选择。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit ccb91d5bd18d8b8b9210ad42e31166f12e92268f --check build/clients/33b98f4b6a469eefd20e175f23e1d853c7cfc000e0cbfcaa91d10c5913d0fbc8/q4t-chat-responses-handoff.tar.gz
```
