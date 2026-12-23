# 核对注册网页搜索的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的网页搜索) · [文件清单](readback.json) · [续答包](../serve-prompt-web-tools-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/73b6dfd3501b27622327fffd93e2d946dfc0728d0455797733c83e0f0c330414/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-prompt-web-tools-reader-20261223/verify.py
```

SHA-256 为 `73b6dfd3501b27622327fffd93e2d946dfc0728d0455797733c83e0f0c330414`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-prompt-file-tools-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 63 项、Node 62 项覆盖注册网页搜索、文件检索、MCP 目录、分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务源码已支持新入口，设备登记保持原样。

回退时从含旧登记的可信检出核对。前包的工具续答会误拒注册网页搜索。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 57a21363a5cf5354282617534db072105f9176d3 --check build/clients/023b5624039a455617fbe662d41d5660512ef770e04712e748c673664ac5c834/q4t-chat-responses-handoff.tar.gz
```
