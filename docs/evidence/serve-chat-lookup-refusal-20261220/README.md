# 发行查询同时收到数字和拒答

2026-12-20 · [#995](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/995) · A01、A07、A12、Q01 · L1 · [接入说明](../../APPLICATION_SERVICE.md#客户端与恢复边界)

用[历史实机传输](../serve-chat-creation-receipt-20261217/README.md)原始数字 792，仅调整回答轮的 `refusal`。
[十组对照](matrix.json)每行依次是是否先中断再查回、字段形态、上一版是否结案、新版是否结案。
缺省和 null 的四组仍可正常结案。空字符串、空白字符串和拒答文本的六组均停止结案。每组工具只读取一次。
通用客户端保留原始消息，判定仅在[项目示例](../../../tools/examples/response_project_receipt.py)中生效。

[前一版实机证据](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/d6cd60cee175253e8e35acc42ea34834221fb3f3/docs/evidence/serve-chat-answer-proof-20261220)用于未改动的双轮传输、同步和恢复机制。
本次仅做字段对照和 55 项项目查询测试，未重新启动模型。前一版已保存的 `final` 沿用当时的判定。
若需追溯历史拒答，应检查当时保存的原始回答。回退前一版时由应用检查拒答，不换键重发或重做工具。

在本提交的仓库根目录执行 `python3 -IB docs/evidence/serve-chat-lookup-refusal-20261220/verify.py` 核对记录。
复现新旧对照需完整 Git 历史和已登记的测试夹具。

```bash
d=docs/evidence/serve-chat-lookup-refusal-20261220
w=.q4t-work/serve-chat-lookup-refusal-20261220
mkdir -p "$w"
git show d6cd60cee175253e8e35acc42ea34834221fb3f3:tools/examples/response_project_receipt.py > "$w/before.py"
python3 -IB "$d/verify.py" "$w"
cmp "$d/matrix.json" "$w/matrix.json"
```
