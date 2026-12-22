# 核对注册提示中后续调用的八文件包

[#1370](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1370) · [SDK 手册](../../SDK_METHOD_COMPATIBILITY.md#核实两轮注册提示) · [文件清单](readback.json) · [六版 SDK 记录](../serve-prompt-declarations-20261223/README.md)

本包的 Responses 读取器按原版的声明与后续输入核对新调用，检查点绑定该目录。
Chat 三个实现与其余文件沿用[上一包](../serve-chat-page-snapshot-20261223/README.md)。
需要核实回填页时，改用[十文件包](../serve-prompt-declarations-package-20261223/README.md)。共享读取器逐文件一致。
本次不变更设备版本。请取含本登记的可信检出，再执行下列操作。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/a18ea7c067f129af01cbed6b0a9a027f6d50320db497ee901dec075ce3f055af/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-registered-call-reader-20261223/verify.py
```

SHA-256 为 `a18ea7c067f129af01cbed6b0a9a027f6d50320db497ee901dec075ce3f055af`。在项目独占租约内给最后一条命令追加归档路径可复核独立目录。
沿用[项目文档查询流](../serve-prompts-business-20261110/background-replay.wire)，原工具定义作为独立副本模拟注册版。
原版本成功续读，切换声明的类型、位置或清空目录时在请求之前停止。旧概率设置及断点合同保留。
Python 与 Node 各 4 项通过。另核实回包不能放宽注册的选择、并行和调用上限。未以工具回包作为业务执行许可。

回退校验用包含上一版登记的可信提交。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 0a087a83ba183027262b6bfce6fb568ef71d035b --check build/clients/b4399e9c1b1198fc14d44b905d3779acd98b138eb97a61615faed516af223ed1/q4t-chat-responses-handoff.tar.gz
```

旧包不能核对这些注册工具变更。已有任务保留原请求、原版、签发包及检查点。
遇到不兼容的登记或断点，不跨包续读。可按已知响应 ID 和原件用新版重新核对。
