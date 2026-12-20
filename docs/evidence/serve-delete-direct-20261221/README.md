# 普通与 beta 路径的 Response 删除回执

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#首次删除已存的-response) · [离线指引](guide.csv) · [输入和产物](change-validation.json)

## 适用范围

#1109，A07、A08、A12，L1。Python 同步、异步和 Node 从同一份完整源码调用
[写入助手](helpers.json)，无需更换 Chat 和 Responses 独立包或设备 rev794。
保留完整路径，只有 beta 路径有 `?beta=true`。多代理头独立选择。
原生 [Responses 删除](../../../src/server/responses_api.cpp) 不接受正文，
成功时只返回请求的 ID、类型 `response.deleted` 和布尔值 `deleted=true`。
直接调用 SDK 专用方法可能丢失回包。助手走原 SDK 单次副本，核对原文后才交付结果。

## 可复核的范围

[用例构造](cases.py)取自[已录制的创建、读取与删除](../serve-responses-creation-receipt-20261217/observation.json.gz)。
真实删除来自普通路径。beta、多代理和故障样本为受控变体。无需联网，没有删除实际数据。
六版 SDK、Python 同步和异步、Node、固定测试密钥以及适用的内存令牌交换，共 18 个入口与身份组合。
每个组合 144 例，[传输记录](observed.json.gz)逐条对照方法、路径、查询、重试序号和多代理头。

| 结果 | 观察数 |
|---|---:|
| 删除确认与原 ID 相符 | 144 |
| 拒绝损坏、重复、缺字段、类型冲突、部分响应和错误状态 | 1,440 |
| 307、308、401、404、409、429、503 各 72 次 | 504 |
| 丢失确认，停在首次请求 | 144 |
| 确认丢失后调用方显式 GET，仍然可见或 404 未知 | 72、72 |
| 多余选择、开关类型错误或预设 Beta 头，在发送前拒绝 | 216 |

共 2,592 次观察。初版 2,520 次结果逐一相同，新增预设 Beta 头的 72 次均在发送前阻止。普通删除的六条[索引记录](../serve-conversation-pages-20261220/sdk.csv)
保留原有的标记重试拒绝，beta 删除的六条保留原有断线结果。
[上版指引](../serve-cancel-direct-20261221/guide.csv)120 项断线处理策略不变。
新增六个 beta 的首次发送入口，总数 96，抽核 864 条正常、损坏和断线观察。
普通路径单列。没有新增丢失写入的结果凭据。

## 复核与回退

```bash
d=docs/evidence/serve-delete-direct-20261221
python3 -IB "$d/verify.py"
python3 -B -m unittest tools.serve_responses.test_write_client tools.serve_audit.test_single_attempt_guide
node --test tools/serve_responses/test_write_client.mjs
```

Python 68 项与 Node 49 项通过。将 [TypeScript 用例](types.mts) 和 `write_client.d.mts` 放在同一工作目录，
`tsc --strict --target es2022 --module nodenext --noEmit types.mts` 通过。
向校验器传入 `--sdk` 和本地 SDK 映射文件可重采并对照。映射为各版本标签到 Python 解释器或 Node 包目录。

回退到 `fcb431433` 时用单次副本发出唯一一次通用 DELETE 并手工核对原文。
若使用旧的 Node 7.47.0 beta 专用方法，请把请求头放在第三参数。
丢失确认时不要再发送。只读查询的 404 或写入的 409 均不能证明删除成功。
