# 独立核对工具续答中的项目标题与引用

[#1395](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1395) · [使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题) · [文件与摘要](readback.json) · [验证回执](change-validation.json)

原十文件包读回工具续答后，应用还要从同版源码取标题示例和依赖。现在可选用十六文件包。
[来源提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/288d342a7a68609080130b7cd495041b954dfd82)固定 Python 和 Node 两个核对入口及全部本地导入。
与[八文件包](../serve-history-reader-20261223/README.md)和[十文件包](../serve-history-package-20261223/README.md)重合的文件逐一相同。
这两包各自的名称、文件和摘要均未改变。

在**含本登记的可信检出**执行。构建机需要 Git、gzip 和 Python。包的 SHA-256 是 `e9eb610e6c9845cf5d194b4ebd566cb03ce8ac9a9baf6391e6561ceda8cd662c`。

```sh
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/e9eb610e6c9845cf5d194b4ebd566cb03ce8ac9a9baf6391e6561ceda8cd662c/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-project-title-package-20261223/verify.py
```

## 验证与回退

* [隔离验证](verify.py)用一个空目录，仅写入校验过的十六个文件。给上面的最后一条命令追加归档路径可以复核
  [Python](read.py) 和 [Node](read.mjs) 的[各九项结果](direct.json)。审批、快照、来源或引用不一致时均停止交付。
  既测了 schema 拒绝错引，也测了 schema 允许任意字符串时按文档原件拒绝错引。失败、未完成或拒答时两端都返回空值。
* 在项目独占租约内再追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)，
  对照[原记录](../serve-verified-project-title-20261223/README.md)的请求、返回值、审批和交付判定。
  使用 Python 2.8.1、2.33.0、3.42.1、3.55.1 版 OpenAI SDK 的同步与异步接口及 Node 6.34.0、7.47.0 版 SDK。
  按 ID、原键、续流、beta 与多代理选择形成 3,120 次模拟操作，包括 600 次交付、80 次拒答、120 次断线和 2,320 次拒绝。
  真实文档与服务记录来自先前验收，本轮未向运行服务发请求，也没有另取源码补齐包内容。
* 构建、校验和交接检查覆盖已有两个包、浅检出、来源漂移、错包、损坏和拒绝覆盖。Git 交接记录不能代替归档实物校验。
  回退使用上述来源提交的完整源码及当时的业务原件。不要把不同包解压到同一目录，也不要重新执行读取工具。
  设备 rev794 没有变化。客户端读取需要应用自己的 SDK 和可信记录，单独核对保存的 JSON 不需要仓库、SDK、网络或模型。
