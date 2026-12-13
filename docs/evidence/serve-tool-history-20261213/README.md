# 工具调用历史页与游标

在此前 Thor 工具业务保存的三份原件上，官方 Python 2.8.1 默认的严格列表接口均返回校验错误。2.33.0 能读列表，却不能通过 `async_` 取得历史自定义调用的异步标志。四版 Python 各对照了三次默认调用。项目客户端新增 `ProgramResponseItem` 和 `ProgramConversationItem`，分别保留存储输入与会话项的合同，同一套工具类型也适用于后续页。Node 可在官方历史项类型上使用 `ProgramHistoryItem`。 [逐版结果](matrix.json) · [公开用法](../../SDK_METHOD_COMPATIBILITY.md)

这三次 GET 源于两组原先通过的 Thor 业务，分别是异步回填后的输入历史、客户端发现和回填后的输入历史，以及服务端发现工具的会话历史。每页 6 项，实际回包均只有一页。四版 Python 同步和异步、两版 Node 共读回原始页面 30 次。客户端逐项核对身份、顺序、异步标志、发现的子工具与父调用关联。 [异步业务原件](../serve-async-business-20261113/business.tar.gz) · [发现业务原件](../serve-tool-discovery-business-20261113/business.tar.gz)

游标合同另用同一批记录每两项组成一页。十个客户端入口通过各自 SDK 的下一页方法共发出 90 次本地 GET，核对原路径、排序、页长、`after` 与终页。四版 Python 分别运行 20 项工具和流式读取单测，包含已存自定义项的必填 ID／状态、允许在会话中出现的未完结形态及错误嵌套字段。两版 Node 均验证消费端编译和类型反例。 [回放驱动](verify.py) · [TypeScript 消费端](consumer.mts)

从仓库根目录运行 `python3 -IB docs/evidence/serve-tool-history-20261213/verify.py` 复核记录，传入 `--sdk-plan build/stored-tool-wire/sdk-plan.json` 可使用安装的 SDK 重跑。本项为 L1 客户端源码交付，预构建客户端与异步工具读取共用下一次适用的综合发行。
