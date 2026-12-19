# 发送前核对 Responses 历史引用的片段边界

[#891](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/891) · A01、A07、A08、A12、Q01 · L1

## 变化与证据

在 `56cb90e59`，配套校验器接受了把 UTF-16 单元或 UTF-8 字节数当作终点、零长度 URL 范围、
文件位置和容器范围越界这五种输入。沿用[原生历史元数据](../serve-history-text-metadata-20261217/README.md)
的 26 条消息。历史验收后条目代码有过改动，本次重新编译并执行当前原生校验器。

- 四版 Python 和两版 Node SDK 在内存中读取构造的回答，再将原输出作为下一轮输入。
  逐一核对 156 份发送正文，未改变消息内容。使用 Python 同步接口与 Node 的异步接口。
- [原生探针](probe.cpp)逐项走普通输入、多代理输入和会话条目检查，共 78 次，三个入口均接受 2 条、拒绝 24 条。
  只执行条目校验，未写入会话或重放模型。
- [配套校验器与独立 OpenAPI 文档](capture.py)各核对 5 个入口、26 个正文。每份文档的 130 组新旧判定中，
  修复 25 次误收，保留 10 次合法通过和 95 次原有拒绝。两个文档使用相同样本，不能相加。
  [原始记录](observations.json.gz)中的 `shape` 表示首个错误由其他规则给出。新增拒绝均核实完整字段路径。
- 单元另验多代理结果、组合字符、文件端点、空值和布尔及小数类型。只核对消息正文及多代理结果，
  不检查模型是否事实上引用了该资料。没有访问被引用的文件或 URI。

## 使用与复核

从含本记录的完整源码加载[配套校验器](../../../tools/serve_protocol/check_contract.py)。见[调用说明](../../APPLICATION_SERVICE.md#responses-的历史消息与引用)。
标准 JSON Schema 工具不会执行 `x-q4t-history-citations`。历史只读查询保持原样。
独立读取器、主备包及设备均未变。若回退至 `56cb90e59`，本地将再次漏报上述五类错误，原生检查仍生效。

```sh
d=docs/evidence/serve-history-citations-20261219
python3 -IB "$d/verify.py"
w=$(mktemp -d .q4t-work/citations.XXXXXXXX)
"$Q4T_SCHEMA_PYTHON" -IB "$d/capture.py" > "$w/after.jsonl"
python3 -IB "$d/verify.py" "$w/after.jsonl"
```

后两条需[固定依赖](../../../tools/serve_protocol/requirements-schema.txt)的开发解释器。
如需重新采集，按 [cases.py](../serve-history-text-metadata-20261217/cases.py) 的顺序取每条 `items[0]`。
[Python](python_sdk.py) 与 [Node](node_sdk.mjs) 从标准输入读一个 JSON 数组，Node 另传 SDK 目录和版本号。
使用[条目合同脚本](../../../tools/ci/responses_item_contract.py)相同的图、源文件和参数编译，
用 `probe.cpp` 代替两个测试源，每行输入一条消息。五个入口的旧结果由相同的采集脚本在修改前取得。
