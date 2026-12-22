# 独立验证含程序与多代理历史的项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/5dc052a97c8b9cd8bb1950e584bd2063e5958441)保留[上一包](../serve-mcp-project-title-20261223/README.md)的十六个文件。
本次更新的六个文件与[十文件包](../serve-registered-program-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。多代理引用需保留原始参与者和选择头。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `2ec5e916ac962ed72b5086d6e727a768fa8a35fab1d5e914ae099afcf6c3b160`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/2ec5e916ac962ed72b5086d6e727a768fa8a35fab1d5e914ae099afcf6c3b160/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-program-project-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[程序与多代理](../serve-registered-program-20261223/README.md)6,880 项。SDK 使用模拟传输，设备版本不变。

无程序与多代理历史时可保留旧包。涉及这类记录时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 19730825e05d8e88eb45fc8af82de5d8efd35333 --project-title --check build/clients/0e4bbe289af58236e951bea0afdd2c68bbc1b99234c8b93fba787c08de5fcb95/q4t-responses-project-title.tar.gz
```
