# 写入和查回时按操作指定幂等键

2026-12-21 · [#1117](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1117) · A08、A12、Q01 · L1 · [单次写入](../../SDK_METHOD_COMPATIBILITY.md#单次写入)

[服务入口](../../../src/server/http_request.cpp)会拒绝重复操作键，并按 SDK 重试计数处理写入。
从 SDK、底层 HTTP 客户端和环境默认头移除 `Idempotency-Key` 与 `X-Stainless-Retry-Count`。
有回执的操作逐次指定一个键，查回保留原键。让 SDK 计算次数。不要把未知结果当作未提交。

## 获取与回退

* [Chat 和 Responses 八文件包](readback.json) `f954a6e6cc64d88914bf491ed78ff16cb01cf3f1eceaffded43b0c287d0aa2da` 按[交接命令](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)核验。
  另取同提交的[写入助手](helpers.json)和[两轮查询](../../../tools/examples/response_project_receipt.py)及其 [Node 入口](../../../tools/examples/js/response_project_receipt.mjs)。
* [Evals 五文件包](eval-readback.json)在本次提交执行下列命令生成，保留 LICENSE。仅在校验通过后使用。
* 回退到 `98d360de2706760f5c9a65acac2ea09e91240815` 的源码、[Chat 和 Responses](../serve-response-selector-headers-20261221/README.md) `61c6c2c05cb5` 和 [Evals](../serve-eval-wire-20261220/README.md) `98b73b2c1d2d` 时，手工排除预设操作头，保留原始请求、键和回执。设备 rev794 未变。

```bash
id=5aed83ddcea091e3f4d3c31091499c74918314524473a332df6baa07a25cc896
mkdir -p "build/clients/$id"
out="build/clients/$id/q4t-eval-readers.tar.gz"
git -c tar.umask=0002 archive --format=tar --mtime=2000-01-01T00:00:00Z 'HEAD^{tree}' -- LICENSE tools/serve_responses/eval_client.{py,mjs,d.ts,d.mts} | gzip -n -6 > "$out"
printf '%s  %s\n' "$id" "$out" | sha256sum --check
```

## 对照和复核

[Python](probe.py) 四版各同步和异步，[Node](probe.mjs) 两版。使用实际 SDK 和内存传输，覆盖普通与 beta Responses、Chat、会话、Batch、Upload 和 Evals。
每种头配置各走 14 条路径，分别返回 404 或丢失确认。比较[原版](before.json.gz)与[新版](after.json.gz)实际发出的路径、键、计数和只查回标志。

| 旧版观测 | 组数 | 新版 |
|---|---:|---|
| 本次显式指定键或无键 | 200 + 80 | 保持一次发送，计数 0 |
| 无键却继承默认键 | 160 | 发送前拒绝 |
| Python 2.x 同时发送默认键和显式键 | 80 | 发送前拒绝 |
| Node 首次请求带计数 7 | 112 | 发送前拒绝 |
| SDK 合并时覆盖预设值，线上未见上述异常 | 768 | 同样拒绝有冲突的默认配置 |

独立 [Node Chat](chat.mjs) 另有 [36 对](chat.json)。7.47.0 从 `OPENAI_CUSTOM_HEADERS` 读入键或计数的 12 组在发送前停止。
正常头和 6.34.0 没读入的配置共 24 组保持原结果。两轮项目查询在创建意图或使用本地记录前检查绑定。
共 247 项定向检查及两套 Node Evals 合同通过。[关联回放](related.py)复核 1,224 组既有选择器、84 组边界和 72 组 Evals 认证观察。
首轮独立评审的 [96 对观察](late.json)以 `797277f16` 为对照。[两版 Node](late.mjs) 各 8 次异步改写共享 Fetch 选项，
原键和计数一度被替换为全局键和 7。私有副本固定选项后保持原值。预设覆盖仍拒绝。
[四版 Python](late.py) 覆盖普通和 beta、同步和异步。3.x 的 16 次克隆时引入环境操作头均在创建意图前拒绝。
两版 Node 各另跑 6 项两轮项目查询检查。首轮合同检查还发现 Node Chat 文件摘要过期，已按唯一的生成差异更新。

覆盖标准 SDK 的客户端组装，不覆盖下游代理改写、自定义传输或服务端持久性。文件及分片的二进制正文另验。

`python3 -IB docs/evidence/serve-sdk-operation-headers-20261221/verify.py` 核对本提交固定记录与源码。
重放时分别将两个版本的两种独立包按原目录解到单独的工作目录，补入对应版本的写入助手和 `compact_client.py`。
在命令后加 `--sdk 版本表 --source 新目录/tools/serve_responses --prior 旧目录/tools/serve_responses`。
版本表按 `python-2.8.1`、`python-2.33.0`、`python-3.42.1`、`python-3.55.1` 指向解释器，按 `node-6.34.0`、`node-7.47.0` 指向 openai 包目录。
关联回放执行 `python3 -IB docs/evidence/serve-sdk-operation-headers-20261221/related.py . 版本表 新目录`。使用无真实凭据和环境默认头的进程。
