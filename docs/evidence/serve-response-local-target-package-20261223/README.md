# 工具续答十文件包

[查回前核对本地原件](../../SDK_METHOD_COMPATIBILITY.md#查回前核对本地原件) · [六版 SDK 对照](../serve-response-local-target-20261223/README.md) · [文件清单](readback.json)

来源提交 `1d75391a0845fdad1bf8e7e8daf6b1988e88431a`。归档 SHA-256 为 `d5beaabde59afad4f5c7a7adea0ed81973fe2c8174937778a9f69bd5e9f28f75`。
相对[前版](../serve-followup-program-package-20261223/README.md)，仅 Python 和 Node 两个共享读取器改变。保留原目录及原断点，勿混用不同版本的文件。

在含本登记的可信检出执行以下步骤。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/d5beaabde59afad4f5c7a7adea0ed81973fe2c8174937778a9f69bd5e9f28f75/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-response-local-target-package-20261223/verify.py
```

上面的离线检查核对登记、来源和前版。需要重放内存传输时，在项目独占租约内为最后一条命令依次追加归档路径和 SDK 路径表。
使用全新临时目录，仅载入本包的 10 个文件，核对 1,440 个组合。

回退时使用完整 Git 历史。旧版需要应用在按键查回或按 ID 读取前自行核对前序 ID 和程序派发原件。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0123aedede1729494fabe7af95522fe3256ebdc3 --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 0123aedede1729494fabe7af95522fe3256ebdc3 --tool-followup --check build/clients/6bd7af2e0289d52fd70a2883b49bcdd399905544e2764fbf0124ae27355d9750/q4t-responses-tool-followup.tar.gz
```
