# Responses 计数与压缩分别选择 beta 和多代理历史

[#1207](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1207) · A07、A08、A12、Q01 · L1 · [调用步骤](../../SERVE_ACCESS.md#按原选择器计数和压缩) · [单次发送表](guide.csv)

## 条件与交付

查询参数 `?beta=true` 和请求头 `OpenAI-Beta: responses_multi_agent=v1` 可分别选择。
[协议声明](../../../tools/serve_responses/build_contract.py)为两条路径提供代理历史类型。
[初始计数](../../../src/server/responses_tokens.cpp)与[独立压缩](../../../src/server/responses_plan.cpp)
各自规定请求体。选择代理历史不会在正文增加生成配置。默认仍使用普通路径和普通历史。

从[同版源码](helpers.json)取助手。Python 同步和异步使用 `multi_agent`，Node 使用 `multiAgent`。
Node 新请求可用 [compactWindow](../../../tools/serve_responses/compact_client.mjs)，内部将尚未等待的 SDK 请求直接交给原始回包读取器。已发起的压缩不能再用这个入口。
设备 rev794 与八文件独立包没有换版。回退到 `0e6c6f950` 时，多代理历史先用单次副本显式指定头和路径，按原文核对结果。失去确认后不要自动重发。

## 可复核的对照

* [旧版对照](before.json.gz)有 56 个 Python 调用因不接受关键字而停在发送前。Node 计数的 8 个调用发送了请求，但丢失了多代理头。旧版 Node 只有读取待处理请求的组合用法，不将它记为新接口失败。
* [当前观察](observed.json.gz)用四版 [Python 同步和异步](probe.py)、两版 [Node](probe.mjs)，覆盖静态测试密钥和适用的模拟工作负载身份。每个入口与身份有 140 例，合计 2,520 次单次 POST。核对原正文、完整路由、头、重试序号及返回值。包括 206、重复键、截断、307、401、429、503 和断线。
* [夹具](replay.py)复用[原计数与压缩样本](../serve-input-count-wire-20261220/README.md)，加入带代理署名的历史。响应只用来检查传输和读取，不能作为新请求的实际计数或推理结果。没有调用 GPU 或联网服务。
* 24 个方法与版本组合更新首次发送入口或证据。各自抽核两种头下的成功、损坏和断线记录。共 1,296 项抽核，原有 120 条事后处理策略、[7,600 条恢复明细](../serve-beta-delete-retry-20261221/matrix.csv)不变。未引入结果回执。

## 离线复核

```bash
d=docs/evidence/serve-compute-selectors-20261221
python3 -IB "$d/verify.py"
python3 -B -m unittest tools.serve_responses.test_write_client tools.serve_audit.test_single_attempt_guide
python3 -B -m unittest tools.serve_responses.test_compact_client
node --test tools/serve_responses/test_write_client.mjs tools/serve_responses/test_compact_client.mjs
```

可向校验器传 `--sdk` 与各版本标签到 Python 解释器或 Node 包目录的本地映射，重新采集对照。
本机 Python 与指南 116 项通过，四版 SDK 各通过 21 项压缩回归，Node 91 项通过。
[类型示例](types.mts)与三个声明文件放在同目录，用 TypeScript 5.9.3 运行
`tsc --strict --target es2022 --module nodenext --noEmit types.mts`，分别对照 Node SDK 6.34.0 和 7.47.0。
