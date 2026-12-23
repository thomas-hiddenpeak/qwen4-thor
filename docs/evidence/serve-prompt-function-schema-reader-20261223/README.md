# 核对注册函数约束的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对注册函数的结果与严格参数) · [文件清单](readback.json) · [续答包](../serve-prompt-function-schema-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/da78d93904b51b944200b19aca717d917403f49abffb306aa6825142aaf2b95a/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-prompt-function-schema-reader-20261223/verify.py
```

SHA-256 为 `da78d93904b51b944200b19aca717d917403f49abffb306aa6825142aaf2b95a`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-prompt-catalog-tools-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 79 项、Node 78 项覆盖注册函数约束、工具名称、操作声明、代码解释器、网页搜索、文件检索、MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务源码已支持新入口，设备登记保持原样。

回退时从含旧登记的可信检出核对。前包可能接受无效函数约束或拒绝合法布尔搜索规则。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit ec3619f0c2be22a23c05e1001127676fe8e1232f --check build/clients/d93c9500c9708d2340385f00b1c4626100ea615524c525ffb5e2880df49f19b5/q4t-chat-responses-handoff.tar.gz
```
