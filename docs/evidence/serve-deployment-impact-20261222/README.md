# rev794 后的证据与部署条件

[#1308](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1308) · Q02、Q03、R08 · L1 · [当前交付队列](../../DELIVERY_QUEUE_2026-12-12.md#验收依赖与排期)

本次从服务源码 `9d895dd79` 核对到合入 #1309 的 `503c05170`。后续冻结须换成实际候选重新比较。
[原始比较](impact.json.gz)发现 277 份新增回执，202 份 L1、75 份 L2，无改写或删除。产物变化为零。
两份回执全部输入相同，275 份至少有一处输入变化。按本次工具的口径，332 条输入路径新增 64、修改 268、删除 0。
其中 15 条有同级或更高且整份未变的回执，313 条只有文件级引用，4 条缺同级引用。逐件复用仍须核实场景和依赖。

## 选用哪个版本

[按首次合入追溯的 24 份 L2](channels.json)列出未归组项、PR、合并提交和文档之外的路径。其余 51 份 L2 已在原有 33 组内。

| 对应 PR | 本次处置 | 下次需要核对的内容 |
|---|---|---|
| #794、#795、#796 | 上轮签封、接续与登记，仅作已发行版本的依据 | 142 条 L2 路径都有同级引用。仅有四条的同级引用全部在原分组之外，分别是项目兼容协议与运行时表、容量复用程序及迁移测试。新协议、新容量和状态迁移仍须对照新的主备身份 |
| #1309 等 18 份 | 7 份 Chat、11 份 Responses 项目查询，交付[完整源码](../../APPLICATION_SERVICE.md#客户端与恢复边界)。#1052 还调整了测试选择 | 项目示例不在设备包中。迁移前保留原目录及可读版本，核对所依赖的客户端和服务。无需为示例各建一次发行 |
| #867、#939 | 同步 Python 与异步 Python、Node 使用 rev794 私有主包和**独立**读取器，写入助手另取同源文件 | 新增 beta 恢复条件，含 [SDK 选择器](../serve-sdk-beta-recovery-20261219/change-validation.json)。在两包各自目录验证按键只查、入口更换后从序号零续读、跨租户拒绝和取消只结算一次。与 beta 删除的重试控制分开 |
| #902 | [过程与最终答复](../serve-structured-phase-20261219/change-validation.json)包含读取器 L1 和源码示例持久化 L2 | 仅将读取器部分列作另一项双包条件。核对过程中间消息单独出现、随后答复或拒答和阶段冲突，覆盖 JSON、SSE 和恢复。示例状态继续从完整源码交付 |

[rev794 两包原始清单核对](../serve-compute-package-20261221/thor.json)各 13 件，逐件对照基线 Git 内容相同。
两包没有 `write_client`，旧 Python 和 Node 读取器均没有 beta 选择器和对 `commentary` 的分支。
现用[独立读取器及配套助手](../../SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)。
新制仅流式、未开启压缩的包也会漏写入助手，另由 [#1310](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1310) 修复。
本次保留原有 33 组并补两组。签封时按组匹配来源集合并检查真实随包文件。旧包与单独试验没有通过新包验收。

## 四条 L1 路径

* [阶段工作流](../../../.github/workflows/host-checks.yml) 在 #1013 后有项目查询步骤。
  [两项门槛测试](workflow.txt)核对触发条件、执行命令和固定提交。
  复用 #1309 首次提交的[选择器原始输出](lookup-pr.log.gz)，其后只改文档和回执。Python 145 项、普通 Node 37 项。
  在主线按阶段变量设置 `Q4T_LOOKUP_SDK_DIR`，锁文件和包声明相同。[Node 24.18.0、SDK 7.47.0](version.txt)
  的[39 项](lookup-sdk.tap)另含普通和 beta 共享查询变化。传输在进程内。
  [PR 检查](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51020105511)与
  [上轮完整 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/50005401522)分别保留。
  后者早于 #1013，本次没有启动完整工作流，仍需在实际候选执行。
* #865 的物理内存前提检查及其单测共两条路径。[只读筛查](platform.json)退出 2。
  已装 CUDA 头文件 13.3，缺少两个 NVML 内存限制符号。未加载驱动、施压或验证整服务硬上限。
  只有可覆盖导入、服务器及驱动分配的机制具备后，才做越额拒绝、健康业务连续及解除压力后恢复的 L2 验证。
* #944 的 `test_release_handoff.py` 核对主备身份和接续记录。
  [17 项结果](audit-units.txt)含内存 8 项及交接 9 项。另有[9 项部署条件反例及合同](conditions.txt)。
  不改变合并门槛或设备登记。

## 复核

在该次交付源码的根目录用完整 Git 历史核实 PR 来源。普通检查省略 `--history`。回退核对逻辑时保留本次清单和新增两项人工检查。

```bash
d=docs/evidence/serve-deployment-impact-20261222
python3 -IB "$d/verify.py" --history
python3 -IB tools/ci/release_evidence.py \
  --since-commit 9d895dd79f1b03821ebcbd4745f3c8f616abc36c \
  --source-commit 503c051702c783eacc5a5547fa6f69aaa0c0d4ca \
  --discover-receipts --impact | cmp - <(gzip -dc "$d/impact.json.gz")
```
