# 不续期地核对已有容器

[#1035](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1035) · 2026-12-20 · L1 · [源码用法](../../SDK_METHOD_COMPATIBILITY.md#容器与文件生命周期)

同一租户下只请求集合，按原始 ID 找到后校验该页的全部记录和游标。每页最多 100 条。原生[集合读取](../../../src/server/containers.cpp)构造公开记录，不会调用刷新活动时间的详情和文件路径。
缺失不证明删除。列表也不能归因文件写入或新建操作，不保证跨页快照。

## 六版 SDK 复核

[49 个场景](cases.py)复用[原生 HTTPS 记录](../serve-container-expiry-20261220/tls.json)中候选与重开后的末次列表。
同名、跨页、过期和错误反例由这些记录构造。无新 HTTP 连接、服务或模型。
[Python](probe.py) 2.8.1、2.33.0、3.42.1、3.55.1 各含同步和异步，[Node](probe.mjs) 6.34.0、7.47.0 各含异步。
全部用普通密钥，除 Python 2.8.1 外另测工作负载身份。认证交换由夹具提供。18 组各 49 项，记录 [882 个结果及发送路径](observed.json.gz)。

* 90 次 running，18 次 expired，72 次 not_seen。按 ID 区分同名对象。
* 522 次拒绝，含参数错误、无法精确表示的时间、含重复字段的 JSON、跨页倒序、返回内容不完整与预算耗尽。
* 401、429、503、307 和断线各 36 次，分别出现在第一页和下一页。即使服务提示重试也没有自动补发。
* Python 24 项、Node 22 项写入助手测试通过。[声明用例](types.mts)在两版 Node SDK 的 TypeScript 严格模式下通过。

```bash
d=docs/evidence/serve-container-observation-20261220
python3 -IB "$d/verify.py"
python3 -B -m unittest tools.serve_responses.test_write_client
node --test tools/serve_responses/test_write_client.mjs
```

在本次提交上用 `python3 -IB "$d/verify.py" --sdk "$sdk"` 重放。参数指向 JSON 文件，键为
`python-版本` 或 `node-版本`，值分别是解释器或 openai 包目录的绝对路径。
[三个源码文件](helpers.json)需一起取用。服务包与独立 Chat、Responses 包均未更换。
回退至 `c00210e99` 后用原始 ID 手工核对集合，保留所有未决写入。
