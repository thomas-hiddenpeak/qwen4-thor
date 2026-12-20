# 两轮项目查询的错误分类

2026-12-20 · [#1053](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1053) · A07、A12、Q01 · L1 · [回执](change-validation.json)

[应用手册](../../APPLICATION_SERVICE.md#发行记录查询的错误处理)列出错误类别与对应操作。
[Python](../../../tools/examples/response_project_receipt.py) 根据异常类型返回分类，
[Node](../../../tools/examples/js/response_project_receipt.mjs) 只对本地错误类提供分类。
[本地进程](../../../tools/examples/js/response_project_store.py)仅输出固定的分类和提示。
保留原 SDK 状态、取消及获取进行中响应的方式。HTTP 409 中的同名错误码不会被认作应用拒答。
HTTP 200 响应中的错误另归为 `lookup_remote`。分类本身不能证明远端有没有执行过请求。

## 验收边界

[修复前](before.json)取自主线 `d91764dde`。[修复后](after.json)继续回放同一批录制。
[12 组对照](probe.py)覆盖 Chat、Responses、同步及异步 Python，
每组分别核对拒答、错误数字和回包身份不符。每个 Chat 案例只发原有两次创建，
每个 Responses 案例在两次创建后只按 ID 查询一次。全部保留未决记录，无成功凭据。

[SDK 实测](contracts.json.gz)使用本机内存传输。四版 Python 的
[Responses 对照](matrix.py)共 96 组，包含同步、异步、普通、beta，逐项检查请求序列和读资料次数。
四版 Chat 各 7 项，新增流内错误后各复验了一次远端同名错误，总计 32 次。
两版 Node 各 17 项，前 15 项与 HTTP 状态、流内错误两个增量分别记录。
对照中既有真实录制也有改写的反例。没有访问外部服务或追加 GPU 测试。

任务目录、读写顺序、服务端、重试与跳转策略不变。实机业务只复用各自原版本的
[Chat](../serve-chat-project-async-20261220/README.md) 和
[Responses](../serve-project-async-20261220/README.md) 接续证据。
本次交付取完整主线源码，独立读取器和设备包未变。回退到 `d91764dde` 时，
保留原目录并用配套源码核对原件。旧版可能用同一提示表示不同错误，不能据此自动重发。

## 评审补验

[#1054 首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1054#pullrequestreview-6430614213)
指出两处遗漏。[首败与复测](review.json.gz)保留直接 Python 入口将损坏的凭据摘要报成未知分类、
Node 遇到空正文时抛出 `TypeError` 的记录。修正本地凭据和应用回包的校验异常，Node 在读流前
检查正文，保留调用方取消。修复后在 Python 两种入口核对损坏的 Chat 和 Responses 目录。
四版 AsyncOpenAI 分别检查 Chat，Responses 使用本地传输。两版 Node SDK 各通过四项，
含普通和 beta Responses、Chat、无正文的 200 与 204、损坏凭据和取消。
应用回包无效仍保留原始记录。任意外部 `ValueError` 不会自动归为应用错误。

## 离线复核

在仓库根目录执行以下命令。另可用装有对应 SDK 的 Python 运行 `matrix.py`，
用 `Q4T_CHAT_PY_SDK` 指定相同版本执行 `AsyncChatTests`。Node 传入
`Q4T_LOOKUP_SDK_DIR` 和 `Q4T_LOOKUP_SDK_VERSION` 可切换到对应的官方 SDK。
[提取脚本](collect.py)保留分批记录并去除异步任务调试路径。

```sh
python3 -IB docs/evidence/serve-project-error-codes-20261220/verify.py
python3 -IB docs/evidence/serve-project-error-codes-20261220/probe.py
python3 -IB tools/ci/selected_unit.py tools/examples/test_response_project_receipt.py
node --test tools/examples/js/test_response_project_receipt.mjs
```
