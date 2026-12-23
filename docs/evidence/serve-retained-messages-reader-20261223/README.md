# 核对历史消息的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对独立保留的历史消息) · [文件清单](readback.json) · [续答包](../serve-retained-messages-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/33b98f4b6a469eefd20e175f23e1d853c7cfc000e0cbfcaa91d10c5913d0fbc8/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-retained-messages-reader-20261223/verify.py
```

SHA-256 为 `33b98f4b6a469eefd20e175f23e1d853c7cfc000e0cbfcaa91d10c5913d0fbc8`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-submitted-messages-reader-20261223/README.md)更新 Python、Node 两个 Responses 读取器，类型声明未变。
Python 87 项、Node 86 项覆盖历史消息、工具名称、操作声明、代码解释器、网页搜索、文件检索、MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务和设备登记保持原样。

回退时从含旧登记的可信检出核对。前包可能将隐藏了图片来源的页面当成引用原件，也可能误拒有原始 URL 的模板引用。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 329a0415a168ffa71598f218c66eea2d1ff1d56c --check build/clients/a1618b97b4fb2c5aeaf562306080c48457f4314d48cea197882dd77b0d55b8de/q4t-chat-responses-handoff.tar.gz
```
