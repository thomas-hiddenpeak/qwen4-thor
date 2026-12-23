# 单轮读取器八文件包

[核对应用工具归属](../../SDK_METHOD_COMPATIBILITY.md#核对工具调用归属) · [六版 SDK 对照](../serve-agent-tool-replay-20261223/README.md) · [文件清单](readback.json)

来源提交 `156504f7ae546e1aa05ef030f36220ff7fdfdd6c`。归档 SHA-256 为 `940fe6b3259c568bccc0420c6de51462e73595a9cc866416077afaad81685ee7`。
相对[前版](../serve-tool-choice-recovery-reader-20261223/README.md)，仅 Python 和 Node 两个共享读取器改变。保留原目录及原断点，勿混用不同版本的文件。

在含本登记的可信检出执行以下步骤。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/940fe6b3259c568bccc0420c6de51462e73595a9cc866416077afaad81685ee7/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-agent-tool-replay-reader-20261223/verify.py
```

上面的离线检查核对登记、来源和前版。需要重放内存传输时，在项目独占租约内为最后一条命令依次追加归档路径和 SDK 路径表。
使用全新临时目录，仅载入本包的 8 个文件，核对 1,760 个组合。

回退时使用完整 Git 历史。旧版需要应用自行核对事件署名和回显身份。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0e98d371d407fd7238d12b03a85b312e1b12ea0e --build
python3 -IB tools/ci/client_handoff.py --source-commit 0e98d371d407fd7238d12b03a85b312e1b12ea0e --check build/clients/8bf34b3bb44e0a992b4ceda704b7a6b7125f2ab85ae5a4b6efbe5075895f9f06/q4t-chat-responses-handoff.tar.gz
```
