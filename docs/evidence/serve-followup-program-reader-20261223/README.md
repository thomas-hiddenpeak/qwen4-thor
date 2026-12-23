# 单轮读取器八文件包

[保留程序派发原件](../../SDK_METHOD_COMPATIBILITY.md#在续答中保留程序派发原件) · [六版 SDK 对照](../serve-followup-program-20261223/README.md) · [文件清单](readback.json)

来源提交 `8c332ffa4be1e40eefb23c9f8cc30eff8c0269c9`。归档 SHA-256 为 `767cdb69646cd0ff9a1dce3b47cc621fe762b9dc30cfbe1e2ec7aba39ec341c6`。
相对[前版](../serve-agent-tool-replay-reader-20261223/README.md)，仅更新共享读取器及其声明。保留原目录及原断点，勿混用不同版本的文件。

在含本登记的可信检出执行以下步骤。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/767cdb69646cd0ff9a1dce3b47cc621fe762b9dc30cfbe1e2ec7aba39ec341c6/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-followup-program-reader-20261223/verify.py
```

上面的离线检查核对登记、来源和前版。需要重放内存传输时，在项目独占租约内为最后一条命令依次追加归档路径和 SDK 路径表。
使用全新临时目录，仅载入本包的 8 个文件，核对两端各 12 个直接读取场景。此包不含续答助手。

回退时使用完整 Git 历史。旧版需要应用另行核对程序派发和原模板版本。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 5c48aecf3c0a006d5012cdfde37ff7c9da756218 --build
python3 -IB tools/ci/client_handoff.py --source-commit 5c48aecf3c0a006d5012cdfde37ff7c9da756218 --check build/clients/8bf8288a869eb4e5691a5aa25f2a5dec1908623255e5b013e61cca176e8eb3b7/q4t-chat-responses-handoff.tar.gz
```
