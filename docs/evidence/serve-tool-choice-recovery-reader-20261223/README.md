# 核对原请求的工具选择的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对原请求的工具选择) · [文件清单](readback.json) · [续答包](../serve-tool-choice-recovery-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/8bf34b3bb44e0a992b4ceda704b7a6b7125f2ab85ae5a4b6efbe5075895f9f06/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-tool-choice-recovery-reader-20261223/verify.py
```

SHA-256 为 `8bf34b3bb44e0a992b4ceda704b7a6b7125f2ab85ae5a4b6efbe5075895f9f06`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-agent-tool-names-reader-20261223/README.md)更新 Python、Node 两个 Responses 读取器，类型声明未变。
Python 94 项、Node 93 项覆盖普通工具选择、托管回执、代理操作重名、搜索激活、继承压缩项、多代理配置、工具名称、操作声明、代码解释器、网页搜索、文件检索、MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务和设备登记保持原样。

回退时从含旧登记的可信检出核对。前包未完整检查普通请求的原始工具选择。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 5e8e3e1730e3f43b025b93223b7786f4953f17be --check build/clients/09ad9792d7b5cfd2efecdca796749a6ae79e2ab19c5cef2d509292b41c5378d6/q4t-chat-responses-handoff.tar.gz
```
