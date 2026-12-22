# 从原始程序派发核对第二次工具调用

[#1292](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1292) · A07、A08、A12、Q01 · L1。
基线 `2abc2c927c63814cfb9e0f89a3932c01d9d0bb04`。[独立包](readback.json) `e19ce06aa2af`，回退 [`589d1cbf91a5`](../serve-parent-history-20261222/README.md)。
[使用方法与边界](../../SDK_METHOD_COMPATIBILITY.md#原程序的第二次工具调用)

## 实际登记查询

[程序重开](../../../src/server/responses_program_execution.cpp)会按[原派发](../../../src/server/responses_program.cpp)恢复工具声明。
旧版读取器能列出第二次调用，却没有获取原声明的途径。用今天的同名声明可能使错误结果通过。
新入口把可信的原请求、原始终态和已知 ID 绑定到当前请求之前的程序及已有子调用。原程序权限和服务内部状态由服务核实。

复用 [#924 的四次 TLS 请求](../serve-program-sheets-20261220/README.md)，只在本机读取留存原件。
[公开归档](../serve-program-sheets-20261220/https.json.gz)中的程序指纹和推理内容已替换为摘要，直接读取会报程序或推理条目无效。
[复核脚本](sheet.py)对四份请求和四份响应先逐字节重算 SHA-256，再给官方 SDK 的进程内传输返回原始响应。
[Python](sheet_read.py)和 [Node](sheet_read.mjs)同时比对 SDK 产生的 JSON 正文。只记录[摘要和固定观察值](sheets.json)。

| 已有业务 | 旧包与候选包的十种运行方式各自结果 |
|---|---|
| 读取 `release.csv` 并组装文件回填 | 均匹配原提交 |
| 程序读取表格后再次调用 `read` 确认 | 旧包全部缺少原声明。候选全部匹配原始调用 ID、调用方、确认结果和保存的下一次提交 |
| 按已存响应 ID 续答、完整重交程序历史后读取结构化答案 | 两种路径都能读到[原登记](../serve-combined-delivery-20261217/issued.json)的 219。旧包只有原始提交可用于此步，不能自行组装上一步的确认 |

这是已有实机业务的客户端回放。没有执行模型、重新读取工具文件、修改服务器存储或换包。未将原件、原程序指纹或推理内容纳入本次交付。

## 诊断、断线和错误

[派生场景](cases.py)从[另一份登记查询](../serve-sdk-parsed-20261222/README.md)构造后续调用与冲突。
原程序只读一次，新增调用、会话、异常和第三次提交仅测试合同。
[采集](collect.py)覆盖 44 个输入、JSON、SSE 和丢尾后同 ID 查回，由四版 [Python](read.py) 同步与异步、两版 [Node](read.mjs) 各执行一次。
对照[旧包](old.json.gz)按其公开接口提供有序历史，[新包](new.json.gz)另附派发原件，缺证反例除外。
每组仅发一次模拟创建，查回至多一次，不发送本地原件。

| 新包检查位置 | 组数 | 预期 |
|---|---:|---|
| 读取时拒绝 | 720 | 派发身份、旧回填、声明、指纹、旧参数、新参数或名称冲突。均未确认错误流式终态 |
| 组装时拒绝 | 180 | 缺原件、结果类型错误或重复回填 |
| 核对提交时拒绝 | 180 | 提交值、父程序或本地凭据混入正文 |
| 正常确认 | 120 | 仍使用原声明，即使本轮同名工具已改变 |
| 中断诊断 | 120 | 失败与截断只读诊断，待执行清单为空 |

旧包的 960 组正常终态在组装时均因缺少原声明而拒绝，另外 360 组只读诊断。
新包确认 200 个终态事件，查回 280 次。终态事件通过后，结果和实际提交仍可能有错。
[上轮 2,880 组](../serve-parent-history-20261222/new.json.gz)与[本轮重读](adjacent.json.gz)逐项一致。
旧采集器会因新包身份不同先中止。本次按新回执核包后才调用上轮的场景和 SDK 驱动。

## 单元回归与修正

Python 487 项、Node 467 项。[声明用例](options.mts)以 TypeScript 5.9.3 严格检查，原始响应 ID 必填，拒绝递归派发。
游标测试初次把工具首帧当成可保存位置。现从创建和进行中事件保存检查点，恢复后更换原件会被拒绝。
两端初次均拦下混入凭据的提交，错误文案有 24 组差异，已在进入存储校验前统一。

[无存储补充](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1292#issuecomment-7939139845)在首轮原型中各两项失败。
完整显式输入可以核对原件。已知未存储的父响应不能用来证明 HTTP 查回目标。
原生[同连接 WebSocket 的缓存](../../../src/server/responses_state.cpp)另按原合同处理。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1295#pullrequestreview-6454158950)在 `89026758c` 提出两项问题。
Python 和 Node 都复现了同批派发的一个程序先完成时，另一个程序无法继续的问题。
现在核对原件内全部程序、调用和历史回填，只给仍开放的程序绑定声明。
同时拒绝初始声明中立即与延迟工具同槽重名。原先旧结果和新结果都写成整数时，原布尔类型会被覆盖。
新增两端各两项回归，包含异步调用、已结束程序、旧参数或结果变更、跨类型重名与不同命名空间的对照。
修订后重读新包、相邻记录和四对原始收发，观察值保持一致。

[第二轮复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1295#pullrequestreview-6454229419)在 `43aa2bdea` 发现两种不同组合，分别在双端复现。
原派发引用分页助手保存的精确数字时被误拒。当前只在其本地历史接受 Python 有限 Decimal 和 Node 分页数字，保留 HTTP 收发的普通 JSON 要求。
同批程序当场结束时，原先漏核已结束程序的指纹及终态。当前按同一批次的发布顺序一起核对，拒绝缺失和改动。
两端各新增两项回归，重采候选与相邻路径及 CSV 对照。

## 复核与回退

在对应提交运行 `python3 -IB docs/evidence/serve-program-dispatch-20261222/verify.py`。
该检查核对公开结果、预期和原始摘要登记。复跑含原件的部分还需本机只读目录 `PRIVATE`，含 `first`、`second`、`stored` 和 `replay` 的 `.request`、`.wire` 文件。
按[独立包复核方式](../serve-effective-settings-20261222/README.md#复核)设置 `SDK_MAP`、`PAIR`，使用 Node 24.18.0。

```bash
set -eu
d=docs/evidence/serve-program-dispatch-20261222
for side in old new adjacent; do
  python3 -IB "$d/collect.py" "$SDK_MAP" "$PAIR" "$side" "$PAIR/$side.json.gz"
  cmp <(gzip -dc "$PAIR/$side.json.gz") <(gzip -dc "$d/$side.json.gz")
done
python3 -IB "$d/sheet.py" "$SDK_MAP" "$PAIR" "$PRIVATE" "$PAIR/sheets.json"
cmp "$PAIR/sheets.json" "$d/sheets.json"
tsc --noEmit --strict --module nodenext --target es2022 "$d/options.mts"
```

回退后保留签发检查点的原包、派发原件和工具账本。没有原始声明时人工核对，禁止凭查回重复执行。
