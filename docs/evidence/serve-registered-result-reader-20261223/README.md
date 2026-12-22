# 核对注册提示中已完成调用的八文件包

[#1376](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1376) · [SDK 手册](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中已完成的调用) · [文件清单](readback.json) · [六版 SDK 记录](../serve-prompt-results-20261223/README.md)

本包的 Responses 读取器按原件核对已结算调用，分别保留条目 ID 和调用 ID，预防重复交付。
Chat 三个实现与其余文件沿用[上一包](../serve-registered-search-reader-20261223/README.md)。
需要核实回填页时，改用[十文件包](../serve-prompt-results-package-20261223/README.md)。共享读取器逐文件一致。
本次不变更设备版本。请取含本登记的可信检出，再执行下列操作。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/2db4170d4e495f42f77b35fb204b1f1502b54cf5c8d701fc4c82cc4ba279ddf6/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-registered-result-reader-20261223/verify.py
```

SHA-256 为 `2db4170d4e495f42f77b35fb204b1f1502b54cf5c8d701fc4c82cc4ba279ddf6`。在项目独占租约内给最后一条命令追加归档路径可复核独立目录。
沿用[项目文档查询流](../serve-prompts-business-20261110/background-replay.wire)，原工具定义作为独立副本模拟注册版。
原版本成功续读，切换声明的类型、位置或清空目录时在请求之前停止。旧概率设置及断点合同保留。
Python 与 Node 各 9 项通过。另核实同步调用与消息顺序、搜索与普通调用的 ID 冲突，以及断点中的历史目标或结果被改写时停止续读。未以工具回包作为业务执行许可。

回退校验用包含上一版登记的可信提交。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit fb18d56149258950a71c705ba0312d7993e008c4 --check build/clients/6fb2259dab750a720a88c0a5ae6fd59599d301c337c7694220a4b84e3f665a89/q4t-chat-responses-handoff.tar.gz
```

旧包不能核对模板里已经结算的客户端调用。已有任务保留原请求、原版、签发包及检查点。
遇到不兼容的登记或断点，不跨包续读。可按已知响应 ID 和原件用新版重新核对。
