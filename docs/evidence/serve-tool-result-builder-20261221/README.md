# 按原调用组装 Responses 工具结果

[#1077](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1077) · A07、A12、Q01 · L1 · [用法与回退](../../SDK_METHOD_COMPATIBILITY.md#组装-responses-工具结果)

[独立包](readback.json) `1dde966fa98619fd3b71271a33e804b9993d9d3a46d688f777c97c4ac1bcfad9`
与[回退包](../serve-response-stream-end-20261221/README.md) `be5caf651fbad94edde581e7c81787c4563fb010781b398aaec6f97051117ff1`
各八文件，更新两端 Responses 读取器与 TypeScript 声明。退回旧包或仍用 rev794 随包版时，
保留原操作键、请求、响应、调用与回执，由应用手工核对结果并组装。无需改变服务或已有任务目录。

原包能提取函数和自定义调用。交给应用的调用仍需由业务核准、执行、记录。
新助手根据原响应 ID 检查终态，按调用 ID 配对，每次至少给出一个新结果。重复、缺失或未知目标停止组装。
可以提供已核实写入的 ID 来补交异步结果。函数按调用时的本地声明核对 JSON 字符串，
自定义工具保留原文。已结束程序、并行搜索使程序启动时声明存在歧义或缺少原声明时，不为子调用生成结果。
媒体数组遵循公开内容形态及来源检查。通用正则、文件权限、内容解码和封存历史仍由服务核实。

## 证据与边界

[输入与期望](cases.py)复用以下原件。衍生的错误数据和外层投影仅用于客户端核对。

- [rev792 发布查询](../serve-project-receipt-recovery-20261217/README.md)保留原 GET 正文和回填。
  [rev794 严格类型查询](../serve-project-typed-20261220/README.md)保留原请求、调用、响应 ID、用量、元数据和回填。
  将后者放入前者的响应外层。已确认两轮原请求只差元数据和工具声明，未将补齐后的外层记作实机原文。
- [项目文档查询](../serve-invocation-type-20261217/README.md)保留同一个调用的错误结果和修正原文。
  以创建空会话后紧接原调用的记录确认当时的空历史。使用原调用和请求字段补出终态，核对错误结果停止、正确结果只生成原会话追加。
- [版本与视频](../serve-tool-video-20261220/README.md)从实际会话页取得声明及两项调用。
  在构造的完成响应中对照缺项、错型和逆序回填。另构造同名、异步、程序归属、拒答和媒体反例。

[Python](client.py) 2.8.1、2.33.0、3.42.1、3.55.1 各测同步和异步，
[Node](client.mjs) 6.34.0 和 7.47.0 各测一次。每个入口 36 组普通和 34 组 beta，
会话追加两组没有 beta 选择器。[700 组新旧对照](observed.json.gz)保留请求顺序、路径和正文。
旧包只提取调用。新包有 190 组经显式 SDK 调用得到预期正文，490 组组装时拒绝，
另 20 组在取回原响应时拒绝缺失的声明。两包各有 260 次同 ID 读取。没有把旧版缺少助手算成误收。
10 种不同正文通过仓库的 Responses 或会话追加合同。[类型用例](types.mts)在两版 Node SDK 上用严格模式编译，
包含缺失请求和 ID、错误结果类型及服务内部帧的反例。

全部 HTTP 交互使用内存传输，模拟写入只检查发出的请求。未实际发送、执行工具或启动模型。
原有服务验收保留原范围。按键查回写入结果和业务操作的去重另行核对。

在仓库根目录运行 `python3 -IB docs/evidence/serve-tool-result-builder-20261221/verify.py` 可离线核对。
重新采集需要具有合同依赖的 Python、固定 SDK 路径表和工作目录，依次作为脚本的解释器和两个参数。
工作目录下的 `old`、`new` 分别放两包解压内容。脚本核对八文件后运行六版 SDK。

## 独立评审与修复

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1078#pullrequestreview-6431635493)指出三处缺口。
在[首版](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/29971efccc54b91f41427b90230939d969f9cc97)与修正版各执行
[108 组对照](review.json)。Python 和 Node 各有 5 个原本缺少依据的结果现在停止组装。
继承前缀、加密推理或同批并行搜索可能改变实际生效的类型。两端各新增 7 个有依据的通过案例，
包括按原 ID 提供的可信记录和已确认空前缀。Node 另修复同名 MCP 标签遮盖本地程序函数的一例。
已复核相同声明、无关槽位与串行搜索。原有 700 组再次通过。
只向本地校验传入历史快照。调用方必须自行确认它覆盖调用前的准确历史。

[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1078#pullrequestreview-6431657318)发现提供
`instructions` 并合法省略 `input` 时继承记录未被接受。[第二版](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/a69339c10944466ef77e033c3e830bbc428fd29b)
与最终包再对照两种历史 ID 的省略、空数组和空值，共 24 组。4 组省略由误拒改为通过，显式空值仍拒绝。
其余 20 组和上述 108 组均未改变。原请求与游标绑定仍区分省略和空数组。

[补验脚本](review.py)无参数可核对记录。重新采集时以工作目录为参数。
在目录内准备最终版 `new.tar.gz` 和 `new`，在 `first` 和 `second` 子目录内同名放置前两版包与解压内容。
原始回复中数值约束在 SDK 转换前的精度问题由 [#1079](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1079) 跟踪。
