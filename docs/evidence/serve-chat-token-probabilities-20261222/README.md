# Chat 对数概率与断线恢复

[#1304](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1304) · A01、A07、A12、Q01 · L1
基线 `663406f09e100e053a46dc2177d6cc6694301f0d`。[当前独立包](readback.json) `b64ef9ff578e`，回退 [`bd5e79c644ed`](../serve-chat-generation-fields-20261222/README.md)。[应用核对方法](../../SDK_METHOD_COMPATIBILITY.md#核对-chat-对数概率)

## 从同一回复读取候选项

[样例](cases.py)用[项目查询副本](../serve-chat-generation-fields-20261222/cases.py)派生正文、拒答与各自的候选 token。每次只替换一处对数概率，共四个位置，每处 14 组输入。浮点舍入可能把合法的负数读成一个整数。正数、非有限结果、非零下溢与错误类型均须拒绝。判断依据是原始十进制数及其转为双精度后的值。

| 每个包的检查 | [上包](old.json.gz) | [本包](new.json.gz) |
|---|---|---|
| 普通 JSON 和分段 SSE 各 336 次 | Python 误收 64 次，Node 误拒 32 次 | 两条路径各接受 168 次，拒绝 168 次 |
| 按原键查回 Chat 元数据写入回执 560 次 | 两端合计误收 80 次，Node 误拒 8 次 | 接受 280 次，拒绝 280 次 |

[Python](read.py) 2.8.1、2.33.0、3.42.1、3.55.1 同步与异步和 [Node](read.mjs) 6.34.0、7.47.0 官方 SDK 经进程内传输查回。核验原路径、原键、只查回标记、单次 POST 和返回原件。普通 JSON 和 SSE 是两端直接读取，在上述六套环境各运行一次。另对照[上包生成字段](../serve-chat-generation-fields-20261222/new.json.gz)和[新包结果](adjacent.json.gz)，4,410 项一致，覆盖原工具调用及回填、用量和 token 字节。

两端各用 20 组损坏前缀测试本地拦截。在 token 及候选中分别放入正负下溢、正数、溢出或布尔值，按 ID 查回和按键重放均未发出请求。两个合法舍入前缀可恢复，另两个不同分数在单次查回后报告冲突。还检查手工高精度值、原件保留和 Node 缺少 `context.source` 的回退路径。未运行真实网络写入、模型或工具。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1307#pullrequestreview-6456345743)发现 Python Decimal 对极端指数的限制。原候选在 `0e1000000000000000000` 上误拒。新包只在声明的 token 概率位置识别真实零，避免同样的写法放宽整数字段与工具声明。12 项定向检查包含正负零、正负非零下溢、溢出和额外声明。Python 3.55.1 和 Node 7.47.0 另用原包和新包核对极端指数的 JSON、SSE 与元数据回执。

## 复核

本提交根目录执行 `python3 -IB docs/evidence/serve-chat-token-probabilities-20261222/verify.py`，核对八个文件、逐个十进制结果及两包回执。[重新采集](collect.py)参数依次为本地 SDK 路径表、含 `old` 和 `new` 解包目录及同名前缀归档的工作目录、`old`、`new` 或 `adjacent` 之一和新的输出路径。输出放在 `.q4t-work/`。
