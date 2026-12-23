# 核对分段工具搜索的八文件包

[单轮恢复](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的搜索历史) · [文件清单](readback.json) · [续答包](../serve-split-search-package-20261223/README.md)

保留原请求和当时选中的注册版本。取含本登记的可信检出，执行下列命令。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/a542a618761cefe9fbb17ab85572721b796d7940eb19c7269109f8359e061c21/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-split-search-reader-20261223/verify.py
```

SHA-256 为 `a542a618761cefe9fbb17ab85572721b796d7940eb19c7269109f8359e061c21`。独立目录复核在项目独占租约内给最后一条命令追加归档路径。
相对[前包](../serve-split-agent-reader-20261223/README.md)更新 Responses 读取器和类型说明。
Python 51 项、Node 50 项覆盖分段工具搜索、原机记录、多代理专有项和引用、MCP 审批与客户端动作历史、注册模板、断点、取消与工具声明。Chat 文件未变。服务源码已支持新入口，设备登记保持原样。

回退时从含旧登记的可信检出核对。前包能核对模板内完整的搜索对，不能核对本次输入补交的引用搜索结果。
此类任务保留当前包、原提交和原版本。旧断点保留签发包，不能跨版续读时用已知 ID 重新核对。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit c0ec8d135aedd5523d6b2689a0782fc060c41c99 --check build/clients/1932c61e5efe6da2d7cad467a20f55258c51d349b43fb2cc0913bd624e755311/q4t-chat-responses-handoff.tar.gz
```
