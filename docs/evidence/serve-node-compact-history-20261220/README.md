# 网页搜索记录、旧式命令和回执查回

[#981](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/981) · [#975](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/975) · L1 · [接入](../../SERVE_ACCESS.md#node-读取压缩窗口) · [包摘要](readback.json)

## 使用和回退

按[独立包说明](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)生成或核对
`2529b55afa00`。新包八个文件中变动三份，分别为两种语言的 Responses 读取器和 Node 类型声明。
Python 压缩另取同一提交的 [四份源码](../../SERVE_ACCESS.md#压缩后继续工具回合)，
以公共会话图校验网页动作及图片。SDK 原始图未改，新增子图来自[原生类型](../../../src/server/contracts/openai_item_types_v1.json)。
历史输入、输出、会话和压缩共享同一个网页类型。其余独立类型图不变。

回退包 [`4dd3b90b4dec`](../serve-node-compact-tools-20261220/README.md)
按主线 `6b3ff24ca85e267b6fc0bbf8483289233751dca8` 核验。使用旧版时，对省略调用键的本地命令、
网页图片历史及有疑问的引用保留原始上下文，另核原始回执。不要补写字段或重发工具。
未换设备版本。自定义工具的公开历史仍依赖 [#976 服务](../serve-compact-retained-20261220/README.md)。

## 测量

所有 SDK 传输均在内存中。Node v24.18.0，TypeScript 5.9.3，OpenAI Node 6.34.0、7.47.0，
Python 2.8.1、2.33.0、3.42.1、3.55.1。旧、新均从核对过摘要的独立包读取。
[观测](observations.json.gz)保存修复前后的结果。新、旧图的正例单测与原有失败也保留。

| 对照 | 每版包的观察 | 旧包 | 新包 |
|---|---:|---|---|
| [标准及 beta 压缩](cases.py) | 两版 Node 共 330 次 | 误收 24，误拒 44 | 114 次核对续接正文，216 次拒绝 |
| [按键查回会话追加](receipts.py) | 10 种 SDK 模式共 470 次 | 误收 80，误拒 108 | 218 次接受，252 次拒绝，每次仅一次查回 |

旧 Node 误拒合法的本地结果别名和部分网页历史，误收不完整的 Unicode、越界引用及只读字段。
旧版 [TypeScript 示例](legacy.mts)报 TS2322、TS2339，新版严格编译和执行均通过。
查回中，旧版误拒按 ID 引用的完整记录或屏蔽结果，按正文恢复时误收缺来源、错误尺寸或多余字段。
[Python](lookup.py) 与 [Node](lookup.mjs) 逐次核验原键、路径、查询参数、原正文和
`q4t_replay_only`，并检查未请求的结果及来源保持隐藏。上述查回均为合成回包。

另与 [#975 的 446 个窗口和 72 项传输故障](../serve-node-compact-tools-20261220/README.md)
及 [#979 的 3,672 组传输和 112 组手册调用](../serve-python-compact-wire-20261220/README.md)
比对，重采的输出摘要相同。四版 Python 各 20 项单测通过。多组对照复用了同五份真实窗口，
不可相加为新增实机请求。服务端对标记和客户身份的核验边界不变。

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/983#pullrequestreview-6428144211)
后每模式另加 22 组原始回包，已计入上表。首轮候选 `20d01428d` 的最初 250 组通过，
新增原文误收 102 组。两端均会把极小小数舍入为整数，或接受来源及搜索词中未配对的代理项。
现按原始数字复核，保留合法的 `50e0`、有效代理对和按原值可表示的整数。
Node 22 及以上提供 `context.source`。遇到图片尺寸 `9007199254740993`，Node 拒绝失真值，
Python 整数字面量可原样保留。查回仅核对网页记录的四个尺寸，其他工具载荷不受该规则影响。

## 复核

[校验器](verify.py)还会在内存中从应用 schema 和单文件 OpenAPI 还原两份旧合同，
核对主线 `6b3ff24ca` 的原始摘要，以排除其他路由的意外变更。

在仓库根执行 `python3 -IB docs/evidence/serve-node-compact-history-20261220/verify.py`。
重采时每次将 `root` 指向单独解开的旧包或新包，`sdk` 为 Node 的 openai 包目录，
`version` 为对应版本号，`python` 为对应 SDK 环境的解释器。只在项目开发目录写临时结果。

```bash
d=docs/evidence/serve-node-compact-history-20261220
python3 -IB "$d/receipts.py" | "$python" -IB "$d/lookup.py" "$root"
python3 -IB "$d/receipts.py" | node "$d/lookup.mjs" "$root" "$sdk"
python3 -IB "$d/cases.py" "node-$version" > "$tmp/cases.json"
node "$d/probe.mjs" "$sdk" "$root/tools/serve_responses/stream_client.mjs" "$tmp/cases.json"
python3 -IB tools/serve_responses/receipt_shapes.py --check
```

将 `legacy.mts` 与各包的两个 Node 文件放入同一开发目录，分别运行
`tsc --strict --skipLibCheck --module nodenext --target es2022 legacy.mts`，
编译成功后执行 `node legacy.mjs`。窗口探针只对 [#976](../serve-compact-retained-20261220/README.md)
的原始记录复用实际后续回复，其余仅检查发送。旧版结果仅供复现。
