# 工具续答十文件包

[核对应用工具归属](../../SDK_METHOD_COMPATIBILITY.md#核对工具调用归属) · [六版 SDK 对照](../serve-agent-tool-replay-20261223/README.md) · [文件清单](readback.json)

来源提交 `0f48b0de93d77d7fb42f3b3cf21995786c956331`。归档 SHA-256 为 `af882f5505edf57ade1142d3dd7eb2266a289068c3f9644c404c82e205722038`。
相对[前版](../serve-tool-choice-recovery-package-20261223/README.md)，仅 Python 和 Node 两个共享读取器改变。保留原目录及原断点，勿混用不同版本的文件。

在含本登记的可信检出执行以下步骤。

```sh
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/af882f5505edf57ade1142d3dd7eb2266a289068c3f9644c404c82e205722038/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-agent-tool-replay-package-20261223/verify.py
```

上面的离线检查核对登记、来源和前版。需要重放内存传输时，在项目独占租约内为最后一条命令依次追加归档路径和 SDK 路径表。
使用全新临时目录，仅载入本包的 10 个文件，核对 1,760 个组合。

回退时使用完整 Git 历史。旧版需要应用自行核对事件署名和回显身份。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0e98d371d407fd7238d12b03a85b312e1b12ea0e --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 0e98d371d407fd7238d12b03a85b312e1b12ea0e --tool-followup --check build/clients/e88d2cf9f37b689f7e7a1b5d02adc1666b174a4b4a68e2509dd9df7f495faa1c/q4t-responses-tool-followup.tar.gz
```
