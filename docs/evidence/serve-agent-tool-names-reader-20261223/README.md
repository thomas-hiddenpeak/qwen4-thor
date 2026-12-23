# 核对代理工具名称的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对代理操作与工具重名) · [文件清单](readback.json) · [续答包](../serve-agent-tool-names-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/cc0f901e7a14efaa55d7f5bfa4f83c2988a263c9ab217ae3f31fe2294798ee3b/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-agent-tool-names-reader-20261223/verify.py
```

SHA-256 为 `cc0f901e7a14efaa55d7f5bfa4f83c2988a263c9ab217ae3f31fe2294798ee3b`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-sealed-followup-reader-20261223/README.md)更新 Python、Node 两个 Responses 读取器，类型声明未变。
Python 90 项、Node 89 项覆盖代理操作重名、搜索激活、继承压缩项、多代理配置、工具名称、操作声明、代码解释器、网页搜索、文件检索、MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务和设备登记保持原样。

回退时从含旧登记的可信检出核对。前包缺少托管代理与客户端函数的重名检查。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 6e4c74ae3456f29b7af7a405f20ce662f4a9b5ce --check build/clients/899757f6ed291606009b7fd48c81146446b09272a490db6c25a04dc006887706/q4t-chat-responses-handoff.tar.gz
```
