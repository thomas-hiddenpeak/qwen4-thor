# 过程更新、结构化回答与两轮项目查询

[#901](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/901) · A01、A07、A12、Q01 · 读取器 L1，示例恢复 L2 ·
[客户端用法](../../SDK_METHOD_COMPATIBILITY.md#结构化回答与过程消息) · [查询示例](../../../tools/examples/response_project_receipt.py)

[OpenAI 的 phase 指南](https://developers.openai.com/api/docs/guides/reasoning#phase-parameter)区分助手过程更新与最终答复。
旧版将单独的过程消息当成最终 JSON，还会把更新后正常给出的答复判为重复。两轮项目查询中，
给归档的唯一回答加上 `phase=commentary`，旧示例仍为版本 792 写入成功凭据。
原始归档没有这些错误。保留服务端原文与存储格式。示例在本地新建 v3 操作，增加回答摘要。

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
  最终版检查仍可见的值，14 项恢复预期，其他项与首版一致。单测 Python 29 项、Node 18 项。
- [同步查询示例](project.py)复用[两轮业务归档](../serve-project-receipt-recovery-20261217/observation.json.gz)及固定发行记录，
  合成进度与断线，按独立包的实际路径载入读取器。[四版共 36 项](project.json)逐项记录结果、
  是否落盘、读取次数和请求顺序。四次混用旧包在创建目录前终止。其余 32 项始终只读一次资料，
  其中 16 次断线各按同一 ID 查询一次。仅过程消息、改写阶段、子代理答案、双重最终回答无成功凭据。
  先更新再给最终版本可恢复，已成功的本地复读不发请求。源码示例测试 41 项。
- 这些反例不说明服务曾产生异常回包。只核对 SDK 保留的字段及本次可见区间，
  不能还原游标之前未提供的事件，也不补证旧版已保存的最终凭据。没有真实网络请求、模型启动或设备登记。

## 首审后补验

[独立首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/902#pullrequestreview-6424499551)复现了事件外层标明子代理却被当成主回答、
同一 ID 同时充当更新与最终消息两个误收，还发现投影可以超过原生的 512 条上限。
初版两端对应的两项反例均失败。修正后核对明示归属、跨位置的 ID 复用、无 ID 的合法投影
和 512、513 两个边界，六版 SDK 复查结果不变。

首审还发现只有终态或第一次 GET 才出现的阶段在退出后丢失。新示例在判定答案前同步摘要，
将已验证的有序输出、状态、回答 ID 绑定到对应操作。新消息可追加，既有前缀不能更换。
新增测试首轮两项夹具失败。逐帧单独复制后，删去流事件阶段不再改动终态。重建旧目录时移除
新读取器才会建立的空文件，并另用原提交源码核验实际旧版升级。

[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/902#pullrequestreview-6424592307)发现显式非字符串 ID 可以绕过查重。
两端均先复现再修复，另验空值、空串、超长、编码错误和 SDK 合成缺省值。
针对完整截回帧边界的情况，追加前另存待提交的长度和摘要，数据同步后原子替换 `answer-tip`。
退出时若两者已相符可以继续提交，单独损坏或丢失摘要记录时停止。

[Thor 主机](host.json)上用[独立进程](host.py)和真实文件系统执行[七个任务、24 次操作](storage.json)。
沿用原生归档和内存传输，七次均读取真实资料一次。各行依次记录动作、结果与请求、成功凭据存在性、摘要文件字节数。
两次在摘要同步后直接退出（76），重开后拒绝改写，保留更新再追加独立答案成功。
一次只写 10 字节退出（77），重开拒绝且无网络操作。锁被占用时未读取资料或发请求。
截回初始头部、删除升级后已同步的历史，均在查询前拒绝。
旧示例及旧包创建的 v2 未完成任务用新版查回成功，原文件逐字节不变。旧版已完成目录复读没有新增文件。
这些检查不包含主机断电、人工整目录回滚或宿主重启。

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

仅在 Thor 的独立验证目录中复现实机文件操作。使用已核验的两份解包文件。

```sh
git show 83ed48f439f2d5e490c22cc559a46850dd865627:tools/examples/response_project_receipt.py > "$w/previous.py"
python3 -IB "$d/host.py" "$w" > "$w/storage.json"
cmp "$w/storage.json" "$d/storage.json"
```

[八文件读回](readback.json)仅两份读取器变化。新包 `259d2e7fea06` 配套当前源码示例。
回退时切回 [`f4366c62ec53`](../serve-original-result-recovery-20261219/README.md)
及 `83ed48f43` 对应示例，应用另查阶段、身份与时间字段。含新摘要的任务留给新版处理，不重发或重写凭据。
