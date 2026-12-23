# 项目标题十六文件包

[查回前核对本地原件](../../SDK_METHOD_COMPATIBILITY.md#查回前核对本地原件) · [六版 SDK 对照](../serve-response-local-target-20261223/README.md) · [文件清单](readback.json)

来源提交 `1d75391a0845fdad1bf8e7e8daf6b1988e88431a`。归档 SHA-256 为 `276e1c1e30234a977514e508baf94ae1463e6bc9072f32cd0d52c051310fceff`。
相对[前版](../serve-followup-program-title-20261223/README.md)，仅 Python 和 Node 两个共享读取器改变。保留原目录及原断点，勿混用不同版本的文件。

在含本登记的可信检出执行以下步骤。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/276e1c1e30234a977514e508baf94ae1463e6bc9072f32cd0d52c051310fceff/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-response-local-target-title-20261223/verify.py
```

上面的离线检查核对登记、来源和前版。需要重放内存传输时，在项目独占租约内为最后一条命令依次追加归档路径和 SDK 路径表。
使用全新临时目录，仅载入本包的 16 个文件，核对 1,440 个组合。

回退时使用完整 Git 历史。旧版需要应用在按键查回或按 ID 读取前自行核对前序 ID 和程序派发原件。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0123aedede1729494fabe7af95522fe3256ebdc3 --project-title --build
python3 -IB tools/ci/client_handoff.py --source-commit 0123aedede1729494fabe7af95522fe3256ebdc3 --project-title --check build/clients/d39e3141eefed6b76fa5ae8c0f4c507fb109bef9ab71e818f2f651f0dbbeef57/q4t-responses-project-title.tar.gz
```
