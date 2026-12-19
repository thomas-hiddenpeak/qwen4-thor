# 过程更新、结构化回答与两轮项目查询

[#901](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/901) · A01、A07、A12、Q01 · L1 ·
[客户端用法](../../SDK_METHOD_COMPATIBILITY.md#结构化回答与过程消息) · [查询示例](../../../tools/examples/response_project_receipt.py)

[OpenAI 的 phase 指南](https://developers.openai.com/api/docs/guides/reasoning#phase-parameter)区分助手过程更新与最终答复。
旧版将单独的过程消息当成最终 JSON，还会把更新后正常给出的答复判为重复。两轮项目查询中，
给归档的唯一回答加上 `phase=commentary`，旧示例仍为版本 792 写入成功凭据。
原始归档没有这些错误。只改变客户端的判定和示例对新结果的选择，保留原文及存储格式。

## 观测

- [原始查询](../serve-program-choice-20261216/http.json.gz)有 18 帧，末帧与同 ID 查询相符。
  [构造脚本](verify.py)保留原流，并生成指定阶段、两条消息、阶段变更、时间字段损坏、
  非成功状态和工具等独立变体。两条消息分别包含合法 JSON 版本 791 和 792。
  [Python](read.py) 2.8.1、2.33.0、3.42.1、3.55.1 同步与异步，
  [Node](read.mjs) 6.34.0、7.47.0 使用官方 SDK 和内存传输。
- [新旧包 1,270 组对照](observation.json.gz)含 JSON 340、完整 SSE 420、数字断点后两帧 300、
  EOF 后尝试同 ID 查询 210，合计含 beta 530。最后一组有 20 次非法阶段在发出补查前即被拒绝。
  逐项检查请求路径与参数、发送次数、回答与工具、终态和游标。终态校验失败不提交终态。
- 共修正 720 组。拒绝 540 次误收的回答和 70 次阶段被改写的非成功诊断。
  恢复 70 次合法更新加最终回答、20 次合法更新加最终拒答。
  另 20 次只交出待处理的工具，不再把过程 JSON 一起交作答案。
  新包合计 470 次答案、40 次待处理工具、20 次拒答、130 次非成功诊断、610 次拒绝。
- 驱动调试时，旧包会同时交出工具和过程 JSON，beta 查询也携带标志。采集时单列该旧行为并校验参数。
  [首包](first-readback.json)的[对照](first.json.gz)中 Python 2.8.1 有 14 次漏检。
  SDK 在 `model_extra` 保留损坏的 `completed_at`，字段集合中没有该键。
  最终版检查仍可见的值，14 项恢复预期，其他项与首版一致。单测 Python 25 项、Node 14 项。
- [同步查询示例](project.py)复用[两轮业务归档](../serve-project-receipt-recovery-20261217/observation.json.gz)及固定发行记录，
  合成进度与断线，按独立包的实际路径载入读取器。[四版共 36 项](project.json)逐项记录结果、
  是否落盘、读取次数和请求顺序。四次混用旧包在创建目录前终止。其余 32 项始终只读一次资料，
  其中 16 次断线各按同一 ID 查询一次。仅过程消息、改写阶段、子代理答案、双重最终回答无成功凭据。
  先更新再给最终版本可恢复，已成功的本地复读不发请求。源码示例测试 37 项。
- 这些反例不说明服务曾产生异常回包。只核对 SDK 保留的字段及本次可见区间，
  不能还原游标之前未提供的事件，也不补证旧版已保存的最终凭据。没有真实网络请求、模型启动或设备登记。

## 复核和回退

在仓库根目录核对已保存的结果。

```sh
d=docs/evidence/serve-structured-phase-20261219
python3 -IB "$d/verify.py"
```

本机重放需准备[六版 SDK 对应环境](../serve-responses-progress-20261219/README.md)。
`SDK_PATHS` 是按 `python-版本` 映射解释器、按 `node-版本` 映射包目录的 JSON 路径。
按[取包步骤](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)核验并将前版和新版分别解到
`$w/old`、`$w/new`，各自保留完整目录结构。脚本会核对解包后的文件身份。

```sh
w=.q4t-work/serve-structured-phase-20261219
python3 -IB "$d/verify.py" --sdk "$SDK_PATHS" --directory "$w" --output "$w/results.json"
```

[八文件读回](readback.json)仅两份读取器变化。新包 `3043823bf4c8` 配套当前源码示例。
回退时切回 [`f4366c62ec53`](../serve-original-result-recovery-20261219/README.md)
及 `83ed48f43` 对应示例，应用另查阶段、身份与时间字段。保留现有任务目录，不自动重发或重写凭据。
