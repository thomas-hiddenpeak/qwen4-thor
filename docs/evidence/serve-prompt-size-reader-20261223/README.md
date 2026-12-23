# 核对注册提示大小的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示的大小) · [文件清单](readback.json) · [续答包](../serve-prompt-size-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/cf6f75a0d2c8594c0d6d1ef4af07289a7111036d2f89913b72e0bba6d58d5ee0/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-prompt-size-reader-20261223/verify.py
```

SHA-256 为 `cf6f75a0d2c8594c0d6d1ef4af07289a7111036d2f89913b72e0bba6d58d5ee0`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-prompt-function-schema-reader-20261223/README.md)更新 Python、Node 两个 Responses 读取器，类型声明未变。
Python 80 项、Node 79 项覆盖注册提示大小、工具名称、操作声明、代码解释器、网页搜索、文件检索、MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务和设备登记保持原样。

回退时从含旧登记的可信检出核对。前包可能接受超限的无工具定义。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit c614bd220ace68d15281dfd0c7494b6e85f61c08 --check build/clients/ae96a334d5925ec835b45cf4c05541b0add7695ac6be3a48c8ee9d6d04aa5b83/q4t-chat-responses-handoff.tar.gz
```
