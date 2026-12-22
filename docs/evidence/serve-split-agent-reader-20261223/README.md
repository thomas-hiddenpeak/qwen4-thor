# 核对分段代理历史的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对程序和多代理历史) · [文件清单](readback.json) · [续答包](../serve-split-agent-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/10c10f9fd7b215865f5261cf6b63f528a8edd9421729dfdcd74e82a35bdf5a98/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-split-agent-reader-20261223/verify.py
```

SHA-256 为 `10c10f9fd7b215865f5261cf6b63f528a8edd9421729dfdcd74e82a35bdf5a98`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-prompt-agent-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 46 项、Node 45 项覆盖原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务源码已支持新入口，设备登记保持原样。

回退时从含旧登记的可信检出核对。前包能核对模板内完整的代理历史对，不能核对本次输入补交的结果。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit f0a21736aa9de867d2282d7af10b2c19340b116a --check build/clients/562528f8dc48557e809195695635f9bcb47f7d97cd0f184402141512ce6c5d14/q4t-chat-responses-handoff.tar.gz
```
