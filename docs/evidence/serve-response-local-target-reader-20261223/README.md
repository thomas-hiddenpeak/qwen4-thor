# 单轮读取器八文件包

[查回前核对本地原件](../../SDK_METHOD_COMPATIBILITY.md#查回前核对本地原件) · [六版 SDK 对照](../serve-response-local-target-20261223/README.md) · [文件清单](readback.json)

来源提交 `83fa2269bf5439b97c978bb2b2f98edde40eafd4`。归档 SHA-256 为 `bb211f487e5771a7a2546ea59ed911582cb3b873a550c029764278c1a46b9f0d`。
相对[前版](../serve-followup-program-reader-20261223/README.md)，仅 Python 和 Node 两个共享读取器改变。保留原目录及原断点，勿混用不同版本的文件。

在含本登记的可信检出执行以下步骤。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/bb211f487e5771a7a2546ea59ed911582cb3b873a550c029764278c1a46b9f0d/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-response-local-target-reader-20261223/verify.py
```

上面的离线检查核对登记、来源和前版。需要重放内存传输时，在项目独占租约内为最后一条命令依次追加归档路径和 SDK 路径表。
使用全新临时目录，仅载入本包的 8 个文件，核对 1,440 个组合。

回退时使用完整 Git 历史。旧版需要应用在按键查回或按 ID 读取前自行核对前序 ID 和程序派发原件。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0123aedede1729494fabe7af95522fe3256ebdc3 --build
python3 -IB tools/ci/client_handoff.py --source-commit 0123aedede1729494fabe7af95522fe3256ebdc3 --check build/clients/767cdb69646cd0ff9a1dce3b47cc621fe762b9dc30cfbe1e2ec7aba39ec341c6/q4t-chat-responses-handoff.tar.gz
```
