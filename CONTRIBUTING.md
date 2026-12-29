# 参与 Qwen4-Thor 开发

人类维护者和 Agent 使用同一套流程。[工程治理](docs/ENGINEERING_GOVERNANCE.md)规定决策权限，
[变更分级](docs/DELIVERY_QUEUE_2026-12-12.md#执行规则)规定验证范围，
[文档维护](docs/DOCUMENTATION.md)说明每类事实的来源。先读 [AGENTS.md](AGENTS.md)。

## 从问题到提交

1. 先查现有 Issue。按可验收的用户场景建单，相关修订复用同一单。写清复现、影响、
   成功与失败条件、真实依赖、验收级别、交付渠道和回退。关联适用的总计划编号。
   去掉凭据、私有请求和设备专属路径。紧急止损保留现场，合入前补齐关联。
2. 核对工作区、远端基线、在途操作和已有回执。Serve 接续按[交接步骤](docs/GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)
   区分源码、独立客户端、设备包与实际运行。复用同一阶段的有效分支。
3. 每个提交只做一件可回退的事，首行写动作和对象，正文解释原因或关键取舍。
   末尾单独一段写主 Issue 的 Git trailer，例如 `Refs: #862`。保留适用的验收回执引用。
   不改写已分享的历史。合并同步基线后若它成为 PR 最后一个提交，也在合并说明中写主 Issue。
4. 对照最终差异更新受影响的手册、状态和追加日志。执行本次适用的测试，
   从干净的已提交工作区运行下面的选择器。基线应当是已核对的目标提交。

先按[独立工作区](docs/DEVELOPMENT_WORKSPACE.md)准备固定版工具检出。引擎 PR 从实际分支根执行，
使用全新的 `.q4t-work/qa-pr` 路径。基线和待验版本分别还原，不能直接比较一次临时提交与原生树。
研发程序变更提交到工具仓，固定版本更新另在引擎仓复核。

```bash
git diff --check origin/main...HEAD &&
  revisions=$(python3 -IB .q4t-work/pinned-tools/tools/engine_workspace.py --engine . --base origin/main --output .q4t-work/qa-pr) &&
  read -r qa_head qa_base <<< "$revisions" &&
  test "$(git -C .q4t-work/qa-pr rev-parse HEAD)" = "$qa_head" &&
  (cd .q4t-work/qa-pr && mkdir -p .q4t-work &&
    python3 -IB tools/ci/check_change.py --base "$qa_base" --head HEAD)
```

## 提交 PR 和独立审查

PR 正文前两行分别写 `Refs: #862` 和 `Q4T-Level: L1`，按实际主 Issue 和最高风险填写。
正文中这两个行首字段保留给机器读取，示例用行内代码。CI 比较本次需要的最低验证级别和新增或修改的回执，
沿用旧回执仍会核对身份。其他关联放在正文，使用普通链接。避免自动关单的关键词。按需保留单独一行的
`Q4T-Evidence: docs/evidence/…/change-validation.json` 或 `Q4T-Test: 测试路径=源码路径`。
写清用户可见变化、检查结果、未验范围、所需渠道和回退。

| 参与者 | 合入前的职责 |
|---|---|
| 作者 | 核对每个提交及主 Issue，报告风险、首次失败、修正和重验，提交最终 head |
| 独立审查者 | 从 Issue、目标基线和候选差异出发，复核正确性、数据与资源边界、反例、文档、回退和验收覆盖。按严重程度给出文件、触发条件、影响和处理建议 |
| 合入者 | 复核 Issue 确实存在且范围一致，检查最终 head、基线、评审、未解决讨论和必需的 `host-contracts`。如基线影响依赖，先更新候选再验 |

每个 PR 都要有独立的人或只读 Agent 审查。记录审查角色、基线和完整 head、
检查范围、结论与未验风险。使用同一个 GitHub 账号时，以绑定受审提交的 **COMMENT**
转录独立 Agent 的意见，明确标注同账号代录。作者自查、CI 通过均不可充当独立审查。
COMMENT 不计作 GitHub 批准。若分支规则要求批准，仍须由有资格的其他账号完成。

阻塞问题先修复再合入。逐项回复处理依据、修复提交和复测结果。非阻塞遗留也要明确处置或关联 Issue。
head 更新后请独立审查者复核变化并留下新结论。使用预期 head SHA 合入，确认主线包含受检版本。
CI 只核对可确定的元数据和合同。人工或 Agent 仍需核实证据适用性和审查真实性。

## 交付和关单

可用渠道按 Issue 中的约定复核。补上合并提交、评审、验收结果、适用版本、获取路径和回退后
再手动关单。等设备发行、外部资源或真实验收的事项保持开放，写明下一动作和解除条件。
一个 Issue 可以关联多个 PR。若后续发现未满足原条件，重开原单并保留失败。
