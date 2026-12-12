# 批量消息、附件与 Run 的写入边界

在 Thor 原生对象库验证两个 POST 入口。向已有线程创建 Run 时保留原有消息及已绑定的向量库；创建线程并运行时由首条消息的附件引入向量库。每批有两条消息，第一条同时把一个本租户的文件交给文件检索和代码解释器。 [10 个请求及持久状态快照](requests.jsonl.gz)

| 第二条消息或准入结果 | 两个入口的结果 |
|---|---|
| 正文类型错误 | 400，错误定位到 `additional_messages[1].content` 或 `thread.messages[1].content` |
| 引用另一租户的文件 | 404，错误与文件不存在时一致 |
| 引用不存在的文件 | 404 |
| 两条消息合法，Run 使用未提供服务的模型 | 404，字段校验后的 Run 准入失败 |
| 两条消息与模型均合法 | 每个入口创建一个 Run、一个后台响应和一个向量库文件成员 |

八个失败请求的线程、向量库、成员、响应四类完整记录在请求前后相等，包含对象版本、正文和关联。两个成功请求均重开对象库，核对消息顺序、末条助手消息的 Run ID、向量库成员及代码解释器文件 ID。测试回调生成合成文本。向量库成员处于 `in_progress`，rev772 的两份程序另有使用真实模型检索项目文档的记录。 [已登记包的检索](../serve-citations-provider-release-20261213/README.md) [重开读回](reopened.jsonl) · [三项定向结果](focused.txt) · [设备](host.json)

本次 404 的公开状态和错误对象与真实供应商业务中的跨租户 404 一致。四版 Python 和两版 Node 对该回包均已读成 `NotFoundError`。可移植检查逐项比较状态、错误内容和已验版本，复用了这部分 SDK 证据。 [原始 SDK 读数](../serve-public-project-provider-20261213/clients.json)

## 下次阶段发行

已从 rev772 主包和独立回退包各自已恢复的 Git 对象读取两个输入文件，并与对应包内记录的源文件摘要核对。对两份临时源码分别应用 PR #492 的两文件补丁，两个角色都得到与合入主线的文件逐字节相同的结果。采样实现、头文件和 Run 准入的相关依赖也与各自的包内源清单一致。发行仍需选择整组候选、构建、验证并登记；此次准备只使用临时源码。 [两份包的输入](next-release-inputs.json) · [已合并的输入修复](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/492)

在仓库根目录运行 `python3 -IB docs/evidence/serve-run-message-atomicity-20261213/verify.py` 可独立复核。可加 `--schema /path/to/openapi.json` 检查官方固定快照的请求、Run、线程和消息定义。
