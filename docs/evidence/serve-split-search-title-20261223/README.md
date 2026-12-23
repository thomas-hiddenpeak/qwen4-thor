# 独立验证含分段工具搜索的项目标题

[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件清单](readback.json) · [交付记录](change-validation.json)

[固定来源](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/414e73ed7cad92ea4a89b6bb2a26a721c0fac37e)保留[上一包](../serve-split-agent-title-20261223/README.md)的十六个文件。
本次更新的三个文件与[十文件包](../serve-split-search-package-20261223/README.md)一致。
应用保留程序、原审批和文档记录。分段搜索需保留模板边界、搜索原件和选择头。读取记录不会执行历史工具。

从含本登记的可信检出构建与检查。SHA-256 是 `cc632a28bf93d700b60e7b4b6a9b11294986dad22b6d066fb25744390639f40b`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/cc632a28bf93d700b60e7b4b6a9b11294986dad22b6d066fb25744390639f40b/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-split-search-title-20261223/verify.py
```

最后一条追加归档路径，复核[双端直接读取](../serve-project-title-package-20261223/direct.json)的 18 项结果。
再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)须持项目独占租约。
空目录仅用归档内容核对[原项目标题](../serve-verified-project-title-20261223/README.md)3,120 项及
[跨段搜索与原件引用](../serve-split-search-20261223/README.md)3,960 项。SDK 使用模拟传输，设备版本不变。

无需跨段配对时可保留旧包。涉及这类记录时保留新版和原件，回退时避免重复执行工具。

```sh
python3 -IB tools/ci/client_handoff.py --source-commit c0ec8d135aedd5523d6b2689a0782fc060c41c99 --project-title --check build/clients/4037992bde35a2ca72e3406d774526193fc0b93d264f5a5ade019a177f24e9b9/q4t-responses-project-title.tar.gz
```
