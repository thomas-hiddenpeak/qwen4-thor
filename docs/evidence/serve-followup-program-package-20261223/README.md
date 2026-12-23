# 工具续答十文件包

[保留程序派发原件](../../SDK_METHOD_COMPATIBILITY.md#在续答中保留程序派发原件) · [六版 SDK 对照](../serve-followup-program-20261223/README.md) · [文件清单](readback.json)

来源提交 `8c332ffa4be1e40eefb23c9f8cc30eff8c0269c9`。归档 SHA-256 为 `6bd7af2e0289d52fd70a2883b49bcdd399905544e2764fbf0124ae27355d9750`。
相对[前版](../serve-agent-tool-replay-package-20261223/README.md)，仅更新共享读取器及其声明和两端续答助手。保留原目录及原断点，勿混用不同版本的文件。

在含本登记的可信检出执行以下步骤。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/6bd7af2e0289d52fd70a2883b49bcdd399905544e2764fbf0124ae27355d9750/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-followup-program-package-20261223/verify.py
```

上面的离线检查核对登记、来源和前版。需要重放内存传输时，在项目独占租约内为最后一条命令依次追加归档路径和 SDK 路径表。
使用全新临时目录，仅载入本包的 10 个文件，核对900 个 SDK 查回组合。

回退时使用完整 Git 历史。旧版需要应用另行核对程序派发和原模板版本。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 5c48aecf3c0a006d5012cdfde37ff7c9da756218 --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 5c48aecf3c0a006d5012cdfde37ff7c9da756218 --tool-followup --check build/clients/af882f5505edf57ade1142d3dd7eb2266a289068c3f9644c404c82e205722038/q4t-responses-tool-followup.tar.gz
```
