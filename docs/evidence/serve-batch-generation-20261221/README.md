# Batch 生成行的原件核对

[主单 #1191](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1191) 从主线 `d884bb4a53d4` 开始。
[用法和停止条件](../../SERVE_ACCESS.md#核对-batch-的-chat-和-responses-生成行)适用于同版完整源码，默认索引的返回格式不变。
本次 L1 只检查离线读取、类型和分发。文件元数据依照原终态重建。没有发出在线请求、执行工具或启动模型。

## 何时需要读原文

早期复现把样例 Chat 的工具替换为未声明名字，另一次改了选择序号。文件索引照常返回 200，
继续按接口核对才发现冲突。首次探针复用了已改动的选择，已隔离样本重跑。
在两段字节和索引可信的前提下，生成行助手会检查原件和接口，仍需应用判断回答和执行权限。

* [文件索引对照](../serve-batch-result-index-20261221/README.md)的 26 个有效样例和 82 个反例在 Python、Node 按整段和分块各过一次。
* [两端记录](observations.json)包括其中 18 份 Chat 和 Responses 的 35 行。保留失败行、取消及不完整终态，
  区分工具调用和回答。默认复核会重新计算记录。两端单元测试各 13 项，另含未声明工具、参数不符、错位、
  拒答、截断、同长替换、负对数概率及极小非零序号。
* [程序表格历史](../serve-program-batch-20261220/README.md)公开样例已用摘要替换部分字段。
  两端均拒绝把其中三个 HTTP 200 当成完整原件。设备上另用未脱敏原件比对提交文件、任务、终态和两份下载的历史摘要，
  两端均核对第 2、4、5 行的 `declared` 为 219，拒绝把另外两个 HTTP 400 作为生成行。
  原始文件留在本机，仓库只保存已有摘要与结果。默认复核只查公开锚点。
* 首轮 Python 的小数保留为 Decimal，使合法的负对数概率被拒。按十进制值核对后再交给读取器，保留非整数舍入反例。
  [首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1192#pullrequestreview-6440544716)发现 Node 在嵌套同名字段 `status_code` 和 `completed_at` 下会让 `1e-500` 变成 NaN 交给业务。现对全部数字先做同一检查，随后只对实际状态字段验证类型，双端回归覆盖两个键。
  首轮取消夹具错用完成时间，改用实际终态对应时间。首次 Python 启动和旧样例回放分别缺少导入路径、稀疏检出文件，补齐后重验。
* [TypeScript 用例](types.mts)用 TypeScript 5.9.3 严格模式分别配合 OpenAI Node 6.34.0 和 7.47.0 通过。
  验证了未绑定引用、误传字符串及未区分结果类型的反例。没有重发 SDK 写入。

## 复核与回退

在完整检出根目录用 `python3 -IB docs/evidence/serve-batch-generation-20261221/verify.py` 复查，需 Node 22 或更新版本。
有对应私有目录时，额外执行 `python3 -IB docs/evidence/serve-batch-generation-20261221/matrix.py "$http"`，
参数为原验收的 HTTP 记录目录。它只读原件，不打印正文。类型检查时将 `types.mts` 放到临时目录的 `sample/`，
将三个同版声明文件 `batch_results.d.mts`、`stream_client.d.mts`、`write_client.d.mts` 放到同级 `client/`，
在临时目录提供对应 SDK 后执行 `tsc --noEmit --strict --target es2022 --module nodenext --moduleResolution nodenext sample/types.mts`。

独立八文件读取器的 SHA-256 为 `97ffd04adf303f8fd2db8761cddbacb314eaa091bb224ce76ddf671b6e39c479`，
[回退版](../serve-chat-diagnostic-prefix-20261221/README.md)为 `49b10851fe167daa028d669f93fb91ab61bc57776c0356f23f7f1855349755f2`。
[逐文件校验](readback.json)中只有 Node Chat 多导出已有的 `validateOutputReceipts`。
[解包检查](package.py)对照原包、源码和实际导出，确认已有解析结果相同且能发现缺少请求要求的概率。
从该提交重做时，向脚本依次传入提交号、新工作目录和原版压缩包路径。
两包均不含 Batch 助手。旧版完整源码保留原始文件与索引，逐接口手工核对。设备仍用 rev794。
