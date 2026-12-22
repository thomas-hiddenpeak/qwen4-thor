# 核对注册提示中条目引用的八文件包

[#1378](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1378) · [SDK 手册](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的条目引用) · [文件清单](readback.json) · [六版 SDK 记录](../serve-prompt-references-20261223/README.md)

本包的 Responses 读取器按模板位置核实引用原件。缺少原件不能靠回显放行工具调用。
Chat 三个实现与其余文件沿用[上一包](../serve-registered-result-reader-20261223/README.md)。
需要核实回填页时，改用[十文件包](../serve-prompt-references-package-20261223/README.md)。共享读取器逐文件一致。
本次不变更设备版本。请取含本登记的可信检出，再执行下列操作。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/0c51d2889ef90293a2823b637a683834067ce4d8ffabb78f048f652e7a55c9a1/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-registered-reference-reader-20261223/verify.py
```

SHA-256 为 `0c51d2889ef90293a2823b637a683834067ce4d8ffabb78f048f652e7a55c9a1`。在项目独占租约内给最后一条命令追加归档路径可复核独立目录。
沿用[项目文档查询流](../serve-prompts-business-20261110/background-replay.wire)，原工具定义作为独立副本模拟注册版。
原版本成功续读，切换声明的类型、位置或清空目录时在请求之前停止。旧概率设置及断点合同保留。
Python 13 项、Node 12 项通过。Python 另核对输入页精确小数与断点。另核对三种引用写法、缺失和更换原件，查回与取消前检查本地合同。未以工具回包作为业务执行许可。

回退校验用包含上一版登记的可信提交。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit c14258be2d96fae2e96dbedea9016acf1660274f --check build/clients/2db4170d4e495f42f77b35fb204b1f1502b54cf5c8d701fc4c82cc4ba279ddf6/q4t-chat-responses-handoff.tar.gz
```

旧包会丢失包含引用的模板目录限制。已有任务保留原请求、原版、签发包及检查点。
遇到不兼容的登记或断点，不跨包续读。可按已知响应 ID 和原件用新版重新核对。
