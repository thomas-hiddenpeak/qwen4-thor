# 核对注册提示中搜索配对的八文件包

[#1374](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1374) · [SDK 手册](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的搜索历史) · [文件清单](readback.json) · [六版 SDK 记录](../serve-prompt-search-20261223/README.md)

本包的 Responses 读取器按原版配对搜索条目，只有已完成的结果才能改变后续工具目录。
Chat 三个实现与其余文件沿用[上一包](../serve-registered-call-reader-20261223/README.md)。
需要核实回填页时，改用[十文件包](../serve-prompt-search-package-20261223/README.md)。共享读取器逐文件一致。
本次不变更设备版本。请取含本登记的可信检出，再执行下列操作。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/93a82056ad3c21888946ad42c00022ef072de984a5e28a570b47d32c20d4c966/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-registered-search-reader-20261223/verify.py
```

SHA-256 为 `93a82056ad3c21888946ad42c00022ef072de984a5e28a570b47d32c20d4c966`。在项目独占租约内给最后一条命令追加归档路径可复核独立目录。
沿用[项目文档查询流](../serve-prompts-business-20261110/background-replay.wire)，原工具定义作为独立副本模拟注册版。
原版本成功续读，切换声明的类型、位置或清空目录时在请求之前停止。旧概率设置及断点合同保留。
Python 与 Node 各 6 项通过。另核实不完整搜索不能启用工具、搜索参数改变时不能续读。未以工具回包作为业务执行许可。

回退校验用包含上一版登记的可信提交。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit d9ffe72c29143bca319f65f5dc92368e3114f878 --check build/clients/a18ea7c067f129af01cbed6b0a9a027f6d50320db497ee901dec075ce3f055af/q4t-chat-responses-handoff.tar.gz
```

旧包不能核对模板里的搜索配对。已有任务保留原请求、原版、签发包及检查点。
遇到不兼容的登记或断点，不跨包续读。可按已知响应 ID 和原件用新版重新核对。
