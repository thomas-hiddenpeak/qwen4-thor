# Chat 工具结果保留原生文本简写

[A01、A08、A12、Q01 · #1342](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1342)。
应用示例见[回填与回退](../../SDK_METHOD_COMPATIBILITY.md#chat-工具结果的原生文本简写)。

## 交付和限制

[八文件独立包](readback.json)的新摘要为
`02a4152a79d16803ad2cc419b793d5cf1cf6982e89d960abce25d872066848e9`，
[上一版](../serve-tool-key-inputs-20261222/README.md)为
`4397d63ba34b2920f822791f9f5859ed1407e89ddd9dd349ae5086bff4bc439c`。
按[生成和复核说明](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)单独取用。
仅 Chat 的两个助手文件变化，设备和工具续答包未改。

Python 和 Node 原本可以从公开页还原省略 `type` 的工具文本，却不能按原样组装同样的回填。
应用可显式开启简写，混合分段、空文本和合法缓存标记均原样保留。
默认、持久执行记录与旧包的新回填仍要求显式文本类型。回退时去掉选项，
新结果用完整标签。保留已发正文和原键，勿为改写历史重发请求或执行工具。

## L1 核对

[21 组样本](cases.py)复用[多轮历史](../serve-chat-conditional-history-20261219/README.md)
和[原始音频引用、拒答与引用标注](../serve-audio-refusal-citations-20261220/README.md)。
工具回复和分页为派生对照。语音前缀取自原始请求和公开页，重新计算组合页的消息 ID。
工具结果投影对照[存储读端](../../../src/server/chat_storage.cpp)的文本聚合、显式类型和原分段。

* [当前 CPU 探针](native.json)在 Chat 和预检各核对 21 组。每条路径有 9 组同时通过请求 schema 与原生规划。
  其中 7 组渲染成功，2 组按预期在渲染前要求解析历史音频。探针没有私有音频库。
  其余 12 组均拒绝，含空数组、显式空类型、类型错误、非法缓存标记和旧式函数数组。
* [Python](client.py) 和 [Node](client.mjs) 通过六版官方 SDK 对照两包，共 252 组。
  新旧包默认都只接受其中 3 种形状。新包显式开启后接受 9 种，54 次内存 POST 逐字段核对 JSON。
  两包累计还原 108 组分页，拒绝 108 组投影或标识损坏的分页。应用提供的错误反馈保留原始坏参数，
  同一调用在正常结果入口被拒绝。
* [采集记录](observed.json.gz)只涉及本地传输和派生读回。未发起网络请求、写入服务、执行工具或加载模型。
  真实语音与原始业务证据保持原范围。未单独验证组合历史在已登记包上的新生成。

[初审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1343#pullrequestreview-6461205077)后复现数组索引第二次读取变为空值的问题。
新包对每个索引只读取一次，覆盖索引和分段属性变动。回执同时绑定 Chat 与视觉请求的两份 schema。

## 复核

[文件身份](change-validation.json)与[校验器](verify.py)一起使用。在仓库根目录运行
`python3 -IB docs/evidence/serve-chat-result-parts-20261222/verify.py` 核对已有记录。
重新采集时用同一提交的 `tools/serve_protocol/build_probe.py --output <工作目录>/native` 构建，
准备已验包的 `old.tar.gz`、`new.tar.gz` 和对应解包目录 `old/`、`new/`。
在项目独占租约内使用安装协议校验依赖的 Python，在上述命令末尾依次追加工作目录和
[六版 SDK 路径表](../serve-confirmed-tool-inputs-20261222/README.md#复核)。
