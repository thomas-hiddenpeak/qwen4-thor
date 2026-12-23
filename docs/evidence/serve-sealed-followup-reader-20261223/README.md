# 核对封存前文的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#区分封存前文和公开输入页) · [文件清单](readback.json) · [续答包](../serve-sealed-followup-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/c068dcc944e66fa6b624836dedaa0b531e257175a1e22cf31f718b5bc2e335ac/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-sealed-followup-reader-20261223/verify.py
```

SHA-256 为 `c068dcc944e66fa6b624836dedaa0b531e257175a1e22cf31f718b5bc2e335ac`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-agent-configuration-reader-20261223/README.md)更新 Python、Node 两个 Responses 读取器，类型声明未变。
Python 88 项、Node 87 项覆盖继承压缩项、多代理配置、工具名称、操作声明、代码解释器、网页搜索、文件检索、MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务和设备登记保持原样。

回退时从含旧登记的可信检出核对。前包无法核对继承窗口首位的压缩项和独立前文。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 9044121d41df86539894035584927fd26c939a44 --check build/clients/0ee739c2969f7dbc52f6f9de379b9b1ac3aa4de557df31bb11eda1e2a8700d20/q4t-chat-responses-handoff.tar.gz
```
