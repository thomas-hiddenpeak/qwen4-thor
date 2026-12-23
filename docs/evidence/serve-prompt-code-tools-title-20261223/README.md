# 独立验证含注册代码解释器的项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/fb15d28ba46e793519173faeb7a0d2237dfaa87f)保留[上一包](../serve-prompt-web-tools-title-20261223/README.md)的十六个文件。
本次更新的六个文件与[十文件包](../serve-prompt-code-tools-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。注册代码解释器需保留容器声明、原代码、输出投影和审批原件。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `975ae3e53af507139c179351ca5ba3ec60db561d3c6f8c7e929dabd3abc70da7`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/975ae3e53af507139c179351ca5ba3ec60db561d3c6f8c7e929dabd3abc70da7/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-prompt-code-tools-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[代码解释器与审批](../serve-prompt-code-tools-20261223/README.md)10,640 项。SDK 使用模拟传输，设备版本不变。

无需注册代码解释器时可保留旧包。涉及这类记录时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit 36855ec77d009a8ebe4010d55c684768471673f3 --project-title --check build/clients/1ea3b2471ca4ba329a54482f7c86e8e0858e8c3c2f5f1700ca6d8a2890fe86e2/q4t-responses-project-title.tar.gz
```
