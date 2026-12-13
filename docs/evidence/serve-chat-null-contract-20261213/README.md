# Chat 缺省、显式 null 与生效配置

本表覆盖冻结官方 Chat 创建合同的 37 个顶层字段。基准输入包含模型 ID 和一条用户消息，未指定工具。35 个可选字段的省略情形共用同一份请求，两个必填字段分别移除。两份签封包的公开 OpenAPI 逐字节相同，均逐项验证。原生观测使用主包同一构建的 11 份静态库，包含正式 Chat 请求规划、模板、输出解析准备和存储选项解析，新增 GPU 启动 0 次。 [字段表](matrix.csv) · [库与程序身份](source.json)

70 种不同请求中，62 种得到有效计划，8 种得到预期字段错误。官方规范在此请求形状中接受显式空值的 26 个字段全部通过。q4t 还允许六个字段取空值，并允许省略模型名。对每个成功的空值请求，实际模板与 11 项生效配置均与基准相同。11 个单独的非默认对照逐项改变了对应值，覆盖采样、流式、存储、停止词、logit 偏置及并行工具模式。 [原始请求、规划输出与错误](observations.json.gz)

流式选项的两个嵌套布尔值接受 true 和 false，显式 null 返回完整参数路径。此表只核对正文中列出的请求形状与规划字段。带工具声明、媒体、不同消息历史和响应投影的其余组合仍按调用链跟踪。实际持久化、流式终态和工具回填的验收记录在 [SDK 方法表](../../SDK_METHOD_COMPATIBILITY.md) 中。

仓库根目录运行 `python3 -IB docs/evidence/serve-chat-null-contract-20261213/verify.py` 可离线重建字段表并核对记录。加 `--official /path/to/frozen-openapi.json` 可用项目已有的 jsonschema 校验同一份官方规范与发行声明。加 `--probe /path/to/q4t_contract_probe --planner /path/to/planner` 可重放原生程序。planner.cpp 使用与 CMake 目标 q4t_contract_probe 相同的编译、链接设置，替换测试入口源文件即可。 [复核程序](verify.py) · [原生规划读取器](planner.cpp)
