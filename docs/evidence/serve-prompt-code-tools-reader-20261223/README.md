# 核对注册代码解释器的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的代码解释器) · [文件清单](readback.json) · [续答包](../serve-prompt-code-tools-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/0c166fce10fb1093f9d8cae16171948588afa24fa90c1b4ee5664ea111064bc5/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-prompt-code-tools-reader-20261223/verify.py
```

SHA-256 为 `0c166fce10fb1093f9d8cae16171948588afa24fa90c1b4ee5664ea111064bc5`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-prompt-web-tools-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 68 项、Node 67 项覆盖注册代码解释器、网页搜索、文件检索、MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务源码已支持新入口，设备登记保持原样。

回退时从含旧登记的可信检出核对。前包的工具续答会误拒注册代码解释器。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 36855ec77d009a8ebe4010d55c684768471673f3 --check build/clients/26dcc92f99602131ed15baa42ebaf7789330a1df874226bb751107bc4ca2e697/q4t-chat-responses-handoff.tar.gz
```
