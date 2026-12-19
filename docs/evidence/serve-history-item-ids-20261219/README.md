# Responses 历史条目 ID 与多代理输入

[#893](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/893) 和 [#894](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/894)
涉及 A01、A07、A08、A12、Q01。L1 只改完整源码中的发送前校验和声明。使用方法见[应用手册](../../APPLICATION_SERVICE.md#responses-的历史消息与引用)。

## 实际差异

在 `0d6b35455`，工具调用配对检查只有在本地可判断历史归属时才会检查 ID。
例如同时输入两次 `{"id":"saved"}`，五个入口均放行。多代理助理消息复用了更严格的输出声明，
导致省略 `logprobs` 的合法文本被拒绝。使用同一组[样本](cases.py)采集[改动前后记录](observations.json.gz)。

- 创建、计数、压缩和两种会话写入各测 25 批。每个入口均保留 8 批合法输入，拒绝 17 批。
  创建和计数各补上 11 次拒绝，另三个入口各补上 17 次，共纠正 73 次误收。新增规则报出原数组的字段、下标和 `id`。
- 前三个入口各测 8 种多代理消息，省略分数与混合拒答每种纠正 3 次误拒。HTTP 助理消息声明另测 8 条，
  仍只接收空数组和合规的非空数组。单元另验返回的输入条目页、已有会话和上一轮响应。
- 配套校验器和内嵌声明的 OpenAPI 文档均使用项目扩展，各比较 149 个输入。改后 52 个通过，97 个拒绝。
  同批样本不重复计数。旧版的 `reject` 也包括由工具配对规则先行拒绝的情况。
- 四版同步 Python、两版 Node SDK 在内存中各接收 53 个构造的单条历史，再分别创建下一轮请求。
  这 318 份正文只验证读写序列化。Python 将非法正分数 `1` 写为 `1.0`，两种写法均被拒绝。
  其他字段逐项保留。复查[引用范围](../serve-history-citations-20261219/README.md)的 130 组结果未变。

## 依据与边界

条目 ID 对照复用[会话探针](../serve-response-media-sources-20261218/probe.cpp)的主机二进制，
核对归档摘要以及 ID、条目、会话和工具合同相关源文件。按样本顺序在同一临时存储新建会话，
首条写入 `saved`，随后核对显式引用等输入。取第二列会话处理结果，第一列的无存储输入整理不解析引用。
未把历史链接的其他模块视为当前全量实现，本轮不涉及文件读取、向量、音频或真实私有状态。
多代理样本复用按当前条目代码编译的[原生条目探针](../serve-history-citations-20261219/probe.cpp)，
取第二列多代理输入结果。探针均无网络和模型服务。

本地校验不解析引用目标，也不验证历史归属。错误路径来自发送前检查。服务端仍裁定实际身份和可见范围。
未改独立读取器、设备或发行包。退回 `0d6b35455` 的配套源码和声明会恢复本地漏报及误拒。

## 复核

```sh
d=docs/evidence/serve-history-item-ids-20261219
python3 -IB "$d/verify.py"
w=$(mktemp -d .q4t-work/history-ids.XXXXXXXX)
"$Q4T_SCHEMA_PYTHON" -IB "$d/capture.py" > "$w/after.jsonl"
python3 -IB "$d/verify.py" "$w/after.jsonl"
```

后两条需要[固定依赖](../../../tools/serve_protocol/requirements-schema.txt)的解释器。
重新采集时，会话探针以一个全新目录名为参数，每行读一批 `batches()` 的逗号分隔 JSON 条目。
多代理探针每行读一个 `agents()` 条目。将各批逐项展开再追加多代理条目，以 JSON 数组输入
[Python](../serve-history-citations-20261219/python_sdk.py) 和 [Node](../serve-history-citations-20261219/node_sdk.mjs)，
Node 另传 SDK 目录和版本。版本与顺序见[复核代码](verify.py)。
