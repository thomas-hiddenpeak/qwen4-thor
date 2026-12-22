# 按原件核对已有函数结果的八文件包

[#1381](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1381) · [SDK 手册](../../SDK_METHOD_COMPATIBILITY.md#按条目-id-核对已有的函数结果) · [文件清单](readback.json) · [六版 SDK 记录](../serve-result-originals-20261223/README.md)

本包的 Responses 读取器按原件还原注册版中已有函数结果的调用号。请求原文保持不变。
Chat 三个实现与其余文件沿用[上一包](../serve-registered-reference-reader-20261223/README.md)。
需要核实回填页时，改用[十文件包](../serve-result-originals-package-20261223/README.md)。共享读取器逐文件一致。
本次不变更设备版本。请取含本登记的可信检出，再执行下列操作。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/abdf52c7f792b2fddc594654e539e50627a2cb1cda337422cd3e4acdbda77f37/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-registered-target-reader-20261223/verify.py
```

SHA-256 为 `abdf52c7f792b2fddc594654e539e50627a2cb1cda337422cd3e4acdbda77f37`。在项目独占租约内给最后一条命令追加归档路径可复核独立目录。
沿用[项目文档查询流](../serve-prompts-business-20261110/background-replay.wire)，原工具定义作为独立副本模拟注册版。
原版本成功续读，切换声明的类型、位置或清空目录时在请求之前停止。旧概率设置及断点合同保留。
Python 15 项、Node 14 项通过。新增原件、目标和状态冲突时的查回与取消前检查。续读失败时不推进断点。另核对公开入口中模板原件与回填 ID 的冲突。未以工具回包作为业务执行许可。

回退校验用包含上一版登记的可信提交。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0a1aded73a2abeaee157660806fd2e6ea63c03e4 --check build/clients/0c51d2889ef90293a2823b637a683834067ce4d8ffabb78f048f652e7a55c9a1/q4t-chat-responses-handoff.tar.gz
```

旧包不能核对带结果 ID 且省略调用号的模板。已有任务保留原请求、原版、签发包及检查点。
遇到不兼容的登记或断点，不跨包续读。可按已知响应 ID 和原件用新版重新核对。
