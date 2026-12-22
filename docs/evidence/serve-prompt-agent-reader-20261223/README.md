# 核对注册提示中多代理专用历史的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对程序和多代理历史) · [文件清单](readback.json) · [续答包](../serve-prompt-agent-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/562528f8dc48557e809195695635f9bcb47f7d97cd0f184402141512ce6c5d14/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-prompt-agent-reader-20261223/verify.py
```

SHA-256 为 `562528f8dc48557e809195695635f9bcb47f7d97cd0f184402141512ce6c5d14`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-registered-program-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 43 项、Node 42 项覆盖原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务源码已支持新入口，设备登记保持原样。

回退时从含旧登记的可信检出核对。前包保留引用路径，不能核对专有项的直接登记。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit d2da047d524807fd3b8eb0c988bb24f7751a4b06 --check build/clients/1ebffc62a182a1cb6d338c0006ffd801ddbd9a7a9731e28fe78a8d97f00436a8/q4t-chat-responses-handoff.tar.gz
```
