# 先核对封存前文再交付项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/c6b21d0f73dd7f6870aa4deda2c8bc71b7a18b8c)保留[上一包](../serve-agent-configuration-title-20261223/README.md)的十六个文件。
本次更新的四个文件与[十文件包](../serve-sealed-followup-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。保留原始参数和结果 schema、严格模式、选择和审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `87c540e8ff2d6e1abd88460acc256b603469ea2ffa78342da2104b4e8e004481`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/87c540e8ff2d6e1abd88460acc256b603469ea2ffa78342da2104b4e8e004481/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-sealed-followup-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[封存前文](../serve-sealed-followup-20261223/README.md)3,400 项。SDK 使用模拟传输，设备版本不变。

私有前文和公开输入页分开保存。旧断点保留签发包，新任务使用新版，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 9044121d41df86539894035584927fd26c939a44 --project-title --check build/clients/a9cb95a0dff62b05ce63f385e4aabefd81eff45e8336e9ba3edee9129939ba9c/q4t-responses-project-title.tar.gz
```
