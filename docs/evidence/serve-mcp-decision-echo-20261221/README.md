# Responses 续答时核对附加的 MCP 审批决定

[#1089](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1089) 接续 [#987](../serve-response-result-owners-20261221/README.md)。基线 `582750d2987e61adbdee23b5d32398a2ef12d2af`。L1。
[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对附加的审批决定) · [独立包](readback.json) · [输入和产物](change-validation.json)

## 用户场景

使用[已有的项目查询和混合回填](../serve-mcp-mixed-resume-20261221/README.md)，保留原审批 ID、实际 MCP 调用和回答。
旧读取器能接受附加的相反决定、其他提案或改写的理由。原生记录没有这类附加条目。
本次用合成反例测试 Python 和 Node 的普通与 beta 路径，没有发送真实审批、访问网络、执行工具或更换设备包。

## 如何判定

- 成功终态中，附加的 `mcp_approval_response` 须和可见原件的条目 ID、提案、布尔决定和理由一致。
  区分理由缺省、null、空串和非空值。理由最多 65,536 字节。未知历史仍可读，已知冲突拦截整轮。
- 对照 `src/server/responses_mcp_preparation.cpp` 的当前决定与历史边界，以及
  `responses_mcp_state.cpp`、`responses_state.cpp` 对决定及两个提案 ID 的处理。
  本地引用或继承记录只能帮助识别矛盾。不能用它们替代调用方明确提交的决定或实际执行回执。
  首次改动曾把本地解析的引用也列为本轮审批，两端既有反例均失败。已撤回该处理，保留原测试。
- 无完整历史时，核对附加决定与同 ID 执行回执，兼容明确拒绝。继承原提案可检查目标和原始参数。
  不凭冲突断言远端未执行。业务方仍负责授权和查账。

## 复核记录

六版 SDK 使用进程内传输。每包 184 个样本，两种选择，四版 Python 同步及异步、两版 Node。
覆盖只含决定、混合回填和会话，分别丢失首次确认或中断流。按键查回 JSON、按键查回流、按 ID 查询及断点续读各 920 次。
每组逐项核对唯一的初次写入和一次只读恢复，包括路径、操作键、正文、可信游标、返回状态与原参数。遇到矛盾不确认终态。

| 读取器 | 返回批准 | 返回拒绝 | 拦截冲突 |
|---|---:|---:|---:|
| [旧包](old.json.gz) | 1,840 | 1,840 | 0 |
| [首次候选](initial.json.gz) | 496 | 496 | 2,688 |
| [修订包](new.json.gz) | 480 | 480 | 2,720 |

[首次候选](initial-readback.json)在 Python 2.8.1 误放 96 次、误拒 64 次。
该 SDK 把额外字段放进消息对象的 `model_extra`，`model_fields_set` 缺少 `reason`。
修正后核对实际存在的字段。表中 960 次正常通过各半为不带附加项与附加项一致。
本表仅描述定向反例。另与原 6,560 次[混合回填观察](regression.json.gz)逐条相等。
原生启动、业务记录和消息投影沿用原验收，未新增设备结论。

## 独立评审修正

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1163#pullrequestreview-6436243060)复现两项首轮对照未覆盖的问题。
按 `src/server/responses_mcp_execution.cpp` 的已存终态复用规则，跨轮决定相同就可以核对实际执行。
旧条目和本次提交各自的理由仍须匹配。保留前一轮条目、压缩封存与明确相反决定的反例。
把提案 ID 和附加决定条目 ID 分开检查，包括独立传入的审阅提案、单独的执行回执和同批的其他提案。
两端各补充定向单元，重新取包复核上述矩阵，结果一致。

## 复现与回退

仓库根执行 `python3 -IB docs/evidence/serve-mcp-decision-echo-20261221/verify.py`。
重新采集须在独立工作目录放置新旧八文件包 `new.tar.gz`、`old.tar.gz` 及相应的 `new/`、`old/` 解包目录。
向 `collect.py` 传入六版 SDK 路径映射 JSON、工作目录、阶段（`old`、`new` 或 `regression`）及新输出路径。
沿用原项目 SDK 和单次写入源码。回退 `ec14a54ee34e` 后手工比对原始决定、附加条目和实际执行回执。
rev794 上同步函数与需审批的 MCP 继续分轮使用。已经提交的请求不得拆开重发。
