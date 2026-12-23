# 先核对多代理配置再交付项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/08d0602dd6e772412e193d97891aa19ee9eeb3ae)保留[上一包](../serve-retained-messages-title-20261223/README.md)的十六个文件。
本次更新的四个文件与[十文件包](../serve-agent-configuration-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。保留原始参数和结果 schema、严格模式、选择和审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `ad2dc4d0f9c850493ce59aaa0f44e7fd08ce575e56133b8941054497e3e73fb2`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/ad2dc4d0f9c850493ce59aaa0f44e7fd08ce575e56133b8941054497e3e73fb2/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-agent-configuration-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[多代理配置](../serve-agent-configuration-20261223/README.md)2,680 项。SDK 使用模拟传输，设备版本不变。

父轮和续答的多代理配置分开保存。旧断点保留签发包，新任务使用新版，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit ccb91d5bd18d8b8b9210ad42e31166f12e92268f --project-title --check build/clients/bbf85c8f883640b768c5e2808129b2d41bbd18c50c81d1fae6fcee5c6e119477/q4t-responses-project-title.tar.gz
```
