# 多代理模板的随包交接

[#1448](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1448) · [交接规则](../../GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态) · [L1 回执](change-validation.json)

需要登记多代理历史时，rev794 保留原始输入。下一次综合发行分别核对主包和回退包。
在原租户下用具名选择器新建并追加模板，核对选定版本的输入计数和生成，拒绝没有选择器的调用，重启和回退后检查保存的输入及输出。
[源码业务验收](../serve-prompt-agent-20261223/README.md)仅覆盖既有候选。

## 漏列原因

原交接检查从 `state` 选取待发行记录。#1403 标有 `installed=false`，没有填写 `state`，证据指向说明页。
因此既没有被加入约束集合，也没有触发漏项错误。版本 2 在构造该集合前核对每个已登记的 L2 Issue。
未安装的条目须指明待集成状态，或明确标注独立交付渠道并保留已验状态。旧版本按原合同读取。

## 复核范围

从 rev794 的运行时来源 `9d895dd79` 到 `cd883efaa` 的[原始报告](impact.json.gz)包含 425 份新增回执，其中 82 份为 L2。
区间内 147 条 L2 输入路径中，33 条有整份未变的同级回执，113 条只有同级文件引用。
监督器测试 `tools/serve_service/test_service.py` 的诊断变化仍只有 L1，按 [#1314](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1314) 保留。
这些数字属于指定提交。#1449 复审后只改测试排版和相应记录，服务未变。

[当时未归组的 26 份 L2 回执](channels.json)中，22 份对应独立项目查询示例，3 份对应上次综合交付及连续性。
仅 #1403 是待随包核对的原生变更。它是五个原生文件当时唯一的同级来源。
本次登记后，待随包验证的映射包含 32 个 Issue 与 31 份不同回执。实际数目取当前交接输出。
未挂接到台账的新增回执仍需按区间检查，不能仅靠新规则发现。

在本次提交的仓库根目录运行以下命令。最后一项需要完整 Git 历史。回退检查实现时一起回退台账版本，保留 #1403 的人工核对要求。

```bash
d=docs/evidence/serve-agent-deployment-20261223
python3 -IB "$d/verify.py"
python3 -IB tools/ci/serve_handoff.py --check
python3 -IB tools/ci/release_evidence.py \
  --since-commit 9d895dd79f1b03821ebcbd4745f3c8f616abc36c \
  --source-commit cd883efaa028f56cb1400f3e0d73e865e4001ce7 \
  --discover-receipts --impact | cmp - <(gzip -dc "$d/impact.json.gz")
```
