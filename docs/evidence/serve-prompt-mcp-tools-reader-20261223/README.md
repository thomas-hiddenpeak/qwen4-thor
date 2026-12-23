# 核对注册 MCP 目录的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的-mcp-目录) · [文件清单](readback.json) · [续答包](../serve-prompt-mcp-tools-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/87195f5e75ba198e86e8959a84c8f2901350537f5ac61611c70a978f0d66292e/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-prompt-mcp-tools-reader-20261223/verify.py
```

SHA-256 为 `87195f5e75ba198e86e8959a84c8f2901350537f5ac61611c70a978f0d66292e`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-split-search-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 55 项、Node 54 项覆盖注册 MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务源码已支持新入口，设备登记保持原样。

回退时从含旧登记的可信检出核对。前包缺少对被实时工具覆盖的原 MCP 声明的完整检查。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit e37a8dfaef17f61c37995ad54710d4ad527a2f7e --check build/clients/a542a618761cefe9fbb17ab85572721b796d7940eb19c7269109f8359e061c21/q4t-chat-responses-handoff.tar.gz
```
