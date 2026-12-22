# Chat 引用位置与历史恢复

[#1300](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1300) · A01、A12、Q01 · L1
基线 `bddb685cd1c4ef8f9416cbe531cf11d91b5e577d`。[当前独立包](readback.json) `ffd026653b63`，回退 [`a7579b919d5d`](../serve-stream-origin-20261222/README.md)。应用使用[原始数字和原始消息](../../SDK_METHOD_COMPATIBILITY.md#核对-chat-引用位置)。

## 同一段话的起点

用户续接带引用的答案时，Python 旧包拒绝写为 `1e0` 的合法位置。相反，Node 在按键查回同一 Chat 的元数据写入结果时，可能把 `1.00000000000000001` 读作 1。现在普通响应和元数据回执均在浮点投影之前核对原始数字。历史保留原字段，流式回复在拼接完成后再检查文本长度。只交付浮点对象的自定义传输无法恢复已经丢掉的精度。

[25 组输入](cases.py)使用汉字、非 BMP 字符、组合字符以及交错拒答。[已存消息页](../serve-chat-mixed-history-20261212/http.json.gz)沿用实机记录的原始正文与拆分，向副本加入同一组引用。原生 [ValidateAnnotations 调用](native.cpp)对正文、分段和已存原文共作出 [75 次判断](native.json)，接受 26 次。末尾索引 6 超过五个码点的短句，但仍在 40 个码点的原消息内。保留这些预期差别。

| 检查 | [上包](old.json.gz) | [本包](new.json.gz) |
|---|---|---|
| 两端读取器，普通和混合历史、已存页、JSON、拆分 SSE，均构造续聊 | 750 次中误拒 144 次，均在 Python | 252 次通过、498 次拒绝，符合原文 |
| Chat 元数据写入回执，单次带键且仅查回的 POST | 250 次中 Python 误拒 56 次，Node 误收 8 次 | 80 次通过、170 次拒绝，符合原文 |

读取器按语言各有 125 个独立检查，随 Python 四个环境、Node 两个环境重复核对。元数据回执使用官方 Python 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步及 Node 6.34.0、7.47.0。传输均在进程内模拟，核对目标、方法、请求体、原键和单次发送。没有真实写入、工具执行、模型启动或换包。另补两端非首选项和 Python 中断前缀反例。其他生成字段见 [#1302](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1302)。

## 首轮检查后的补验

[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1303#pullrequestreview-6455492174)指出，旧 Node 恢复逻辑会把零与负零的等值位置误判为冲突。新增回归覆盖按 ID 查询或按键重放、已见或未见结束标记、两种零的先后顺序，并保留位置真正改变时的拒绝。另验手工历史中的 BigInt 和显式精确数值。元数据查询还核对指数较大的零系数和非零下溢，在带原始数字及省略原始数字的两种解析方式下均通过。附加单元不计入上表。

首轮分级检查曾因输入语义清单中的 Python 摘要过期而失败。用项目生成器复核，更新两端客户端源文件摘要，其他规则未变。

[第二轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1303#pullrequestreview-6455581539)还发现手工保留的零系数可能带有原生整数字段无法读取的指数。单独对照原生校验器与 Python Decimal、Node ExactJsonNumber，`0e2147483647` 和 `-0e-2147483648` 通过，超出两端各一位时拒绝。手工输入按实际发出的写法核对。

## 复核

在本提交根目录执行 `python3 -IB docs/evidence/serve-chat-citation-offsets-20261222/verify.py`，逐项复核独立包约束、十进制结果、原生报错字段和两端回执。单独重建原生对照时，使用项目主机编译器。

```bash
d=docs/evidence/serve-chat-citation-offsets-20261222
w=$(mktemp -d .q4t-work/chat-citation-XXXXXXXX)
TMPDIR="$PWD/$w" g++-14 -std=c++23 -I. -Iinclude -Wall -Wextra -Werror \
  -ffunction-sections -fdata-sections -Wl,--gc-sections "$d/native.cpp" \
  src/io/json.cpp src/server/{input_contract,output_schema,mcp_content,http_response}.cpp \
  -o "$w/native"
python3 -IB -c 'import runpy,sys
for _,row in runpy.run_path(sys.argv[1])["cases"]():
    for key in ("plain","mixed","saved"):
        print(row[key])' "$d/cases.py" | "$w/native" > "$w/status"
python3 -IB -c 'import json,sys
assert open(sys.argv[1]).read().splitlines()==[s for row in json.load(open(sys.argv[2])).values() for s in row]' "$w/status" "$d/native.json"
```

重新[采集客户端回执](collect.py)时，依次传入六版 SDK 路径表、包目录、`old` 或 `new`、新的输出路径。包目录内使用同名解包目录及以组名加连字符为前缀的原包。采集器先验摘要，再调用 [Python](read.py) 和 [Node](read.mjs)。
