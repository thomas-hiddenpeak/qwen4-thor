# 资料检索中断后按原始条件交付结果

[#1267](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1267) · A07、A08、A11、A12、Q01 · L1。
基线 `7a03619e5675403e69ba9a6fb22eb90959d75657`。复用已保存的命中与原生规划探针，未重新检索、写入、启动模型或变更登记。

## 接手续读

使用[八文件包](readback.json) `54b768514769` 及[同版源码分页助手](pages.json)。见[取包和核验](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。
独立包更新两端读取器，Node 的分页检查另取同版源码。在途任务继续使用原签发版本。
退回 `e4a1adb3accc` 时，依据原始报文复核每条生效声明、条数、阈值、属性及结果分数。

使用已核对的原始请求、历史和租户。以下回调只在流已中断且获准查回时读取同一 ID。
回调和读流应采用同一选择及普通或 beta 入口。Python 异步客户端换用 `retrieve_stored_response_async`。

```python
def lookup(rid):
    return retrieve_stored_response(client, body, response_id=rid, beta=beta,
                                    retrieval_include=["file_search_call.results"],
                                    tool_history=history)
```

```js
const retrieveStored = id => client.responses.retrieve(id, {
  include: ["file_search_call.results"], ...(beta ? { beta: true } : {})
});
```

Node 回调直接返回 SDK 请求。提前解析为对象时，读取器无法追溯已经丢失的精度。
属性筛选按十进制比较。Python 保留历史小数，普通分数按原生双精度比较，等于门槛可通过。
若无法还原声明或收到异常分数，保留原页、原响应和已确认的游标，不要自行降低阈值或重发查询。

## 核对范围

[场景](cases.py)使用 [Thor 两条命中](../serve-file-search-business-20261112/included.wire)和
[原生 CPU 流](../serve-responses-file-search-cpu-20261112/native-file-search-sdk/included.wire)。
保留原命中作为对照。上下文 ID、历史声明和反例中的属性及分数为本次构造。
用[已验探针](../serve-history-declarations-20261222/host-link.json)核对 [192 份生效声明](native.json.gz)，
分别检查初始工具和合并原会话、前序响应、客户端工具搜索结果后的目录。原生规划不判定合成命中是否真实。

[四版 Python 同步及异步](read.py)和[两版 Node](read.mjs)均使用官方 SDK 进程内传输。
每种入口各 384 组，普通及 beta 各半，含单次 JSON、完整 SSE、序号 13 后的末帧和断流后的同 ID 查回。
先读取历史，核对请求次数、路径与选择，交付时逐条比对文件 ID、文件名、正文、分数和属性。
[逐组复核](verify.py)另查拒绝阶段、终态与确认序号，查回不消耗新的流序号。

| 每版的 3,840 组 | [旧包](old.json.gz) | [修订包](new.json.gz) |
|---|---:|---:|
| 交付 | 1,284 | 2,052 |
| 条数、阈值或属性与结果不符 | 252 | 972 |
| SDK 转换前拦住异常分数 | 0 | 480 |
| 分页时无法保留约束精度 | 0 | 144 |
| 读取器拒绝限制或筛选值 | 2,304 | 192 |

Python 恢复 1,344 组原本被误拒的合法交付。旧包还有 576 组缺少交付依据，其中 480 组的原始分数
`0.99999999999999999` 或 `1.00000000000000001` 被读成 1，另 96 组 Node 在约束舍入后放行。
新包允许原生 17 位格式，例如 `0.69999999999999996` 可以表示双精度的 `0.7`。

**仍需精确数值的情形**　336 组在声明处停止。其中 240 组的阈值无法由客户端按原十进制数回读。
其余 96 组是 Node 的属性筛选，含 48 组 `0.7 < 0.70000000000000001` 合法匹配，Python 可直接复核。
这些停止不计作正常交付。高精度筛选继续列入[有限队列](../../DELIVERY_QUEUE_2026-12-12.md#当前有限队列)。

## 复核

从本提交的仓库根目录执行 `python3 -IB docs/evidence/serve-search-history-decimals-20261222/verify.py`。
如需重新采样，按[前版工作目录说明](../serve-history-declarations-20261222/README.md#复核入口)
准备两套包和源码分页助手，运行本目录 [collect.py](collect.py)，新结果写到忽略目录。
首次 Node 采样因夹具仍匹配函数声明的错误而停止，改为仅接受检索历史的精度错误。
Python 断线回查改用保留原始回包检查的公开助手，旧版受影响的 768 组单独复核，结论不变。
