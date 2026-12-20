# Python 在压缩窗口续接前核对原始响应

[#979](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/979) · L1 · [接入说明](../../SERVE_ACCESS.md#压缩后继续工具回合) · [四文件摘要](files.json)

## 接入与回退

从同一提交的 `tools/serve_responses/` 取 `compact_client.py`、`program_client.py`、`write_client.py` 和 `stream_client.py`。
前者新增 `compact_window` 和 `compact_window_async`，在 SDK 解码前读取原始回复，按公开输入核对历史。
先核对 HTTP、重复成员、编码和数值，再检查用量、标记、角色及命令归属。
服务负责最终核验标记与客户身份。遇到错误保留原上下文，先核实已发请求，不自动续接或执行工具。

只有第一个文件变化，设备 rev794 与 Chat/Responses 独立包均不含这套新入口。含自定义工具的公开窗口还需要
[#976 的服务](../serve-compact-retained-20261220/README.md)。回退至主线提交
[`458bafe8157f`](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/458bafe8157f4cb442b7230b7f831a9b5d4a80f8/tools/serve_responses)
时，仍可用 `CompactWindow.model_validate(..., strict=True)` 读取已核验的存档。对新请求失去原始响应时须保留原上下文，
解码后的对象无法发现重复键或分段传输。

## 实测

[内存传输](probe.py)使用 Python SDK 2.8.1、2.33.0、3.42.1、3.55.1 的同步、异步模式，
均覆盖标准及 beta 压缩。每种模式在两条路由分别复现 206、Content-Range、重复 object、
负总数、空窗口和缺末尾标记。原示例接受了这 96 组错误，另保留 16 组成功对照。

| 新入口结果 | 每种模式 | 共 8 种模式 |
|---|---:|---:|
| 核对下一轮的实际发送正文 | 113 | 904 |
| 原文或窗口拒绝 | 336 | 2,688 |
| SDK 返回跳转或 HTTP 错误 | 10 | 80 |
| 合计 | 459 | 3,672 |

每种模式复用 [#975 的对照](../serve-node-compact-tools-20261220/README.md)。公开自定义工具正例按服务回包省略内部状态，
另外保留旧存档和异常反例。五组 #976 原始窗口、追加内容及后续回包直接复用，共 40 次续接。
其余对照只核发往传输替身的请求，不能据此主张服务接受了派生标记。
新增用例包括等值指数写法、数值失真、本地命令、图像策略和带小数的搜索参数。
首次夹具把整型计数的指数写法解成浮点，摘要与整型不符。现以原始整数为期望值，保留失真小数反例。

三版支持工作负载身份的 SDK 另有 12 个首次 401，使用本地令牌替身，均只发一次。
[手册示例](example.py)单独按包路径运行 112 组，正常结果仅续接一次，故障均不续接。
四版各通过 20 项单测。本轮未访问网络或 GPU，未更换设备版本。

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/980#pullrequestreview-6428021574)后，
在提交 `bdf048642` 的读取器上[直接调用原始回包校验](first_review.py)。每版 80 组，误收 60 组，
误拒仅以结果 ID 指向原命令的两个合法窗口。按同版 `stream_client.py` 的既有检查核对
原始附件、参数、引用及审批，保留明确缺省的目标字段。校验十进制往返，防止旧式浮点相等掩盖改写。
新增样本已计入上表的最终传输观察。该轮观测和最初 96 组分别使用不同的旧入口，不能相加计数。

[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/980#pullrequestreview-6428040799)
另加每版 40 项。提交 `ba5904807` 每版误收 8 项只读字段或残留的加密内容，
误拒 10 项合法网页搜索记录。修复后仅在输入合同规定的位置拒绝只读字段，保留函数参数中的同名内容。
图片来源、可选尺寸和动作按照原生形状核对。已包含在最终传输对照中。
独立会话读取器及应用 schema 的同步见 [#981](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/981)。

[第三轮](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/980#pullrequestreview-6428069093)
对提交 `56d21d788` 每版增加 38 组标准和 beta 网页历史。2.8.1 误拒 12 组，2.33.0 误拒 6 组，
两版 3.x 全部匹配。独立声明保留窗口的五种状态与三种动作，单测保留旧 `find` 存档，
公开入口只接受 `find_in_page`。以上新增传输对照计入总表。

## 复核

在仓库根目录执行 `python3 -IB docs/evidence/serve-python-compact-wire-20261220/verify.py`，
按[输入与变体](cases.py)重算[观测](observations.json.gz)中的请求摘要、路由及次数，并检查示例和四文件身份。
重采集时将新旧配套文件分别放入开发目录，以对应 SDK 环境的 Python 运行下列命令。
`old` 和 `new` 表示两个客户端目录，`python` 表示相应解释器。三轮受审目录分别设为 `first`、`second` 和 `third`。

```bash
d=docs/evidence/serve-python-compact-wire-20261220
"$python" -IB "$d/first_review.py" "$first"
"$python" -IB "$d/first_review.py" "$second" input
"$python" -IB "$d/first_review.py" "$third" web
"$python" -IB "$d/probe.py" "$old" old
"$python" -IB "$d/probe.py" "$new" new
"$python" -IB "$d/examples.py"
"$python" -B -m unittest -v tools.serve_responses.test_compact_client
```
