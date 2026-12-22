# Responses 后台取消前核实本地记录

[#1294](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1294) · A07、A08、A12、Q01 · L1
基线 `191e621746b17a81fb07a6726a6a0ce1097250c3`。[八文件包](readback.json) `cd718d21ebdf`，回退 [`e19ce06aa2af`](../serve-program-dispatch-20261222/README.md)。
[调用说明](../../SDK_METHOD_COMPATIBILITY.md#发送取消前核对本地记录)

## 取消哪一次后台查询

程序发起第二次项目登记查询，操作员准备取消。按[原派发样本](../serve-program-dispatch-20261222/cases.py)构造后台版，分别继承会话或上一条响应。若应用取错了此前的快照、原始派发或审批记录，旧版要到收取取消回执后才报错，任务可能已经停止。
现在发送前用同一份本地副本检查工具目录、原始派发、MCP 审批及终态读取所用的格式和审核模式。收到回复后独立校验目标与内容。应用仍须从可信账本确认租户、任务 ID 和操作意图。

## 回放

[输入](cases.py)在两种继承方式、普通与 beta 两种入口上各 25 类，另有 26 类目标与审批组合各走普通及 beta，共 152 个输入。用[采集器](collect.py)核对两份包及文件摘要后，调用官方 [Python 同步和异步](read.py) 与 [Node](read.mjs)。客户端默认重试设为两次，传输记录方法并核对路径、查询、无正文和初次发送。断线在本地注入。驱动只有在已经发送一次 POST 且未读到合格回执时，才显式发一次同 ID 的 GET。没有实际网络请求、模型执行或设备变更。

| 场景 | 每包组数 | [上一包](old.json.gz) | [候选包](new.json.gz) |
|---|---:|---|---|
| 历史、引用、程序、结果或审批冲突 | 560 | 先 POST，再由驱动 GET。两次受相同冲突影响 | 本地报错，零次请求 |
| 无法解析的格式根引用或错误审核模式 | 80 | 先 POST，再由驱动 GET | 本地报错，零次请求 |
| 误用上一条响应 ID | 40 | 已 POST 并接受取消回执 | 零次请求 |
| 当前 MCP 提案、决定或执行目标与原记录冲突 | 160 | 已 POST 并接受取消回执 | 零次请求 |
| MCP 决定相同、无关审批、未解析记录、部分字段、已执行或未提供历史 | 120 | 一次 POST，已取消 | 相同 |
| 已执行的结果错误与拒绝冲突，或中断调用目标与参数不符 | 120 | 已 POST 并接受取消回执 | 零次请求 |
| 审批后执行失败，或中断字段与已知记录相符 | 80 | 一次 POST，已取消 | 相同 |
| 正常、仅有未解析引用、未提供历史、只提供继承历史及已解析引用 | 200 | 一次 POST，已完成 | 相同 |
| 取消成功 | 40 | 一次 POST，已取消 | 相同 |
| 丢回执、回复 ID 或子调用父 ID 冲突 | 120 | 一次 POST 和一次显式 GET | 相同，按原 ID 读到完成状态 |

另取[工具取消回归](../serve-cancel-tools-20261222/README.md)中全部 180 个取消样本，用新包重读 [1,800 组](adjacent.json.gz)文件、网页、解释器和程序记录，逐项一致。未变的订阅和 GET 样本保留原回执。
Python 490、Node 470 项通过，含调用期间改变本地历史、收回不符的参数后不重发。测试初版缺少原生空 metadata，补齐后旧端仍进入传输。
首次 92 个输入仅覆盖历史、回执和正常路径。另发现[两个相同入口的问题](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1294#issuecomment-7939860589)，原型会在读到无效格式或审核模式前发出请求。
格式样本最初还漏了回显的 verbosity，改为仅替换 format 后再核对具体错误。Python 和 Node 的根引用诊断措辞不同，[检查程序](verify.py)逐版本断言，无放宽。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1297#pullrequestreview-6454424017)指出同一审批 ID 的本轮决定与既有提案或执行目标可能冲突。
在 `07650b57f` 的本地复现中，这八类冲突及[两类上一响应目标](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1294#issuecomment-7940038071)都能得到取消成功。
现在只针对本轮明确决定的审批 ID 核对已知字段。失败但没有原因时不猜测审批结果。重复相同决定可改变原因，部分记录及无关历史不阻塞。
[第二轮复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1297#pullrequestreview-6454482852)还发现两类可见记录未纳入核对。
[原生执行](../../../src/server/responses_mcp_state.cpp)可在收到结果后报告内容错误，[中断项](../../../src/server/responses_api.cpp)保留已收到的参数。
`9b9974eb4` 仍会发送这两类有冲突的请求。修订后按执行错误和拒绝分别匹配，保留无原因的失败和相容的中断前缀。新增 200 组。
新包 1,520 组中，960 组本地拒绝、440 组仅发一次取消、120 组由驱动再读一次。对照包同项均已发出取消。

## 复核和回退

在对应提交用 `python3 -IB docs/evidence/serve-cancel-preflight-20261222/verify.py` 核对记录。
重采时按[独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)核验两份文件。SDK_MAP 的键为采集器列出的六个版本，值为 Python 解释器或 Node 包目录。PAIR 内有 old、new 两份解包目录和加相应前缀的归档。

```bash
d=docs/evidence/serve-cancel-preflight-20261222
for side in old new adjacent; do
  python3 -IB "$d/collect.py" "$SDK_MAP" "$PAIR" "$side" "$PAIR/$side.json.gz"
  cmp <(gzip -dc "$PAIR/$side.json.gz") <(gzip -dc "$d/$side.json.gz")
done
```

回退保留原包、游标和工具账本，在业务侧核实全部本地记录后再取消。已发送的请求只按原 ID 查回，保留未决状态。
挂起读取另见 [#1296](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1296)。
