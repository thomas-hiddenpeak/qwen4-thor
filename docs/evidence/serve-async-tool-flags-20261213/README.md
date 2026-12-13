# 异步工具与工具发现的客户端合同

rev778 的 Python 2.8.1 读取器在服务端和客户端发现工具时都报 `union_tag_invalid`。Python 2.8.1、2.33.0 能保存回包的 `async: true`，应用却无法从 `call.async_` 读取。2.33.0 还接受发现结果中类型错误的异步标志。Node 6.34.0 的声明缺少异步标志及已发现子工具的调用方、输出 schema。对照用的两个客户端文件均核过 rev778 主包、回退包的 SHA-256。 [逐版对照](matrix.json) · [两份包的清单](../serve-tools-stream-release-20261213/registration/packages.json)

源码读取器通过下列已有 Thor 请求的 L1 回放。四版 Python 各走同步、异步严格入口，两版 Node 使用公开 SDK 及实际编译的 TypeScript 消费端。每个入口回放 13 个请求，包含 5 条 SSE 流共 194 帧，逐项核对原始 POST/GET、JSON 字段、流顺序、调用 ID 与答案。测试使用本地 HTTP transport，共 130 次 SDK 交换。 [异步业务原件](../serve-async-business-20261113/business.tar.gz) · [发现与回填原件](../serve-tool-discovery-business-20261113/business.tar.gz)

| 业务 | 核对结果 |
|---|---|
| 命名空间内异步函数与自定义工具 | 工具声明和调用均可读取异步标志；自定义工具在途时，同一会话独立回答 42，随后按原调用 ID 回填，返回项目文档标题和行号。 |
| 服务端发现 | JSON 和 SSE 均保留搜索参数、服务端执行、可空调用 ID、命名空间及延迟加载标志。发现的函数保留输出 schema。两种工具回填均返回项目文档引用。 |
| 客户端发现 | 按搜索调用 ID 提交工具声明，按后续函数调用 ID 提交结果；按两个响应 ID 分别读取已存搜索及最终答案。历史 GET 省略了创建回包中的空 `logprobs`，两个原件分别核对。 |

每版 Python 另跑 18 项受影响单测，校验省略、显式 null、真假值、错误类型及发现项必填字段。Node 两版均校验 5 个编译期反例，7.47.0 的资源与事件类型同官方声明双向可赋值。历史函数参数终帧的名称位于调用项，使用随项目提供的 `CompatibleStreamEvent` 读取这份原件。 [回放与判定](verify.py) · [类型反例](controls.mts)

在仓库根目录运行 `python3 -IB docs/evidence/serve-async-tool-flags-20261213/verify.py` 可复核原件与记录。传入 `--sdk-plan build/stored-tool-wire/sdk-plan.json` 可用本机六版 SDK 和编译器重跑。通过 `--registered-clients` 可指定挂载的 rev778 `engine/clients`。本项只交付客户端源码，设备使用 rev778；需要预构建文件的部署随下一次适用的综合发行取得。
