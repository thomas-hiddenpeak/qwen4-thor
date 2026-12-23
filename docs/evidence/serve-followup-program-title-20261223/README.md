# 项目标题十六文件包

[保留程序派发原件](../../SDK_METHOD_COMPATIBILITY.md#在续答中保留程序派发原件) · [六版 SDK 对照](../serve-followup-program-20261223/README.md) · [文件清单](readback.json)

来源提交 `8c332ffa4be1e40eefb23c9f8cc30eff8c0269c9`。归档 SHA-256 为 `d39e3141eefed6b76fa5ae8c0f4c507fb109bef9ab71e818f2f651f0dbbeef57`。
相对[前版](../serve-agent-tool-replay-title-20261223/README.md)，仅更新共享读取器及其声明和两端续答助手。保留原目录及原断点，勿混用不同版本的文件。

在含本登记的可信检出执行以下步骤。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/d39e3141eefed6b76fa5ae8c0f4c507fb109bef9ab71e818f2f651f0dbbeef57/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-followup-program-title-20261223/verify.py
```

上面的离线检查核对登记、来源和前版。需要重放内存传输时，在项目独占租约内为最后一条命令依次追加归档路径和 SDK 路径表。
使用全新临时目录，仅载入本包的 16 个文件，核对900 个 SDK 查回组合。

回退时使用完整 Git 历史。旧版需要应用另行核对程序派发和原模板版本。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 5c48aecf3c0a006d5012cdfde37ff7c9da756218 --project-title --build
python3 -IB tools/ci/client_handoff.py --source-commit 5c48aecf3c0a006d5012cdfde37ff7c9da756218 --project-title --check build/clients/1564a2bb04cb1d51dab3fbcc37236ba4ecf4088146e7552753b5ce6de74250fe/q4t-responses-project-title.tar.gz
```
