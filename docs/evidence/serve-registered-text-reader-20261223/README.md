# 按注册提示核对输出格式的八文件包

[#1383](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1383) · [SDK 手册](../../SDK_METHOD_COMPATIBILITY.md#核对继承的输出格式) · [文件清单](readback.json) · [六版 SDK 记录](../serve-verified-project-title-20261223/README.md)

本包的 Responses 读取器用已选版本核对输出约束和详细程度。请求中的整个 text 选项优先。
Chat 三个实现与其余文件沿用[上一包](../serve-registered-target-reader-20261223/README.md)。
需要核实回填页时，改用[十文件包](../serve-registered-text-package-20261223/README.md)。共享读取器逐文件一致。
本次不变更设备版本。请取含本登记的可信检出，再执行下列操作。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/552b9b9ff6065693960f242c5cd24bbb9876f92c3364392f2d9cb03a6639e773/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-registered-text-reader-20261223/verify.py
```

SHA-256 为 `552b9b9ff6065693960f242c5cd24bbb9876f92c3364392f2d9cb03a6639e773`。在项目独占租约内给最后一条命令追加归档路径可复核独立目录。
沿用[项目文档查询流](../serve-prompts-business-20261110/background-replay.wire)，原工具定义作为独立副本模拟注册版。
原版本成功续读，切换声明的类型、位置或清空目录时在请求之前停止。旧概率设置及断点合同保留。
Python 18 项、Node 17 项通过。新增无效格式的查回与取消前检查、重启后版本约束改变及原断点保护。未以工具回包作为业务执行许可。

回退校验用包含上一版登记的可信提交。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 79c4e62d813caf9fdbdcc39443f33e2e7c9eaf2d --check build/clients/abdf52c7f792b2fddc594654e539e50627a2cb1cda337422cd3e4acdbda77f37/q4t-chat-responses-handoff.tar.gz
```

旧包无法凭模板格式检查答案。已有任务保留原请求、原版、签发包及检查点。
遇到不兼容的登记或断点，不跨包续读。可按已知响应 ID 和原件用新版重新核对。
