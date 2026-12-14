# 发行前按部署条件复核来源

2026-12-15，Q02、Q03 的 L1 检查通过。只读 Git 对象，没有运行历史版本的校验器、加载模型或改变登记。下列数字固定在 [#606 的合并提交](base.txt)，后续提交须读取自己的报告。

## 复现与修复

[最小复现](mode_probe.py) 用两个临时仓库分别只改变一份输入和一份校验脚本的可执行位，Git 文件内容保持相同。[旧报告](before.json) 漏掉两次变化。[新报告](after.json) 能标出两个路径。若结果文件或校验器变化，该记录不再提供任何当前输入的引用。明确声明的删除只与同样的缺失状态匹配。

[14 项单元检查](tests.log) 覆盖了权限恢复、同名文件重新出现、共享记录、组外引用、浅历史、未提交的队列修改及 L1 记录不能证明 L2 输入等情况。[本地复核](verify.py) 在独立临时仓库重放权限反例，按归档数据复算筛选结果，可以在浅克隆执行。实际生成报告必须有完整 Git 历史。

## 旧基线的复核结果

[压缩报告](impact.json.gz) 包含原来 12 个部署条件、两个共享记录和按路径归类的变化。除新增分析段和等树合并提交号外，其余部分与上一轮保存的报告一致。

| 检查 | 结果及含义 |
|---|---|
| 54 份记录、1,219 个结果文件引用 | 结果无变化。53 份记录至少一项输入发生变化，1 份全部输入保持 |
| 103 个变化输入 | 按当前合并选择器的最低检查级别计，L1 有 37 个，L2 有 66 个 |
| 82 个输入 | 找得到同级或更高等级的当前文件记录，但关联记录都有其他输入变化 |
| 32 个输入 | 至少一个涉及它的部署组只能从组外找到当前文件的同级或更高等级记录 |

末两行可重叠。某个输入在别处经过检查，仍需确认业务场景、依赖和结果是否对应。对已证明等价的部分沿用原证据，对缺少覆盖的部分补相关合同或实机组合。数字不表示失败的用例数，也不能自动批准换包。路径等级只给出下限。

## 使用

在本次队列及后续提交中，三个共享记录的路径来自同一提交的 `execution_queue.next_integrated_release.evidence_supplements`。命令行附加路径与清单取并集。完整历史中的当前主线可直接执行以下命令。

```bash
python3 -IB tools/ci/release_evidence.py --source-commit "$(git rev-parse HEAD)" --impact
```

复现归档里的旧基线时，旧队列没有上述字段，需显式指定当时的两项共享记录。

```bash
d=docs/evidence/serve-release-impact-20261215
python3 -IB tools/ci/release_evidence.py --source-commit "$(cat "$d/base.txt")" --impact \
  --supplement docs/evidence/serve-shared-contract-probe-20261214/change-validation.json \
  --supplement docs/evidence/serve-native-relink-20261214/change-validation.json
```

工具按运行时检出的 [路径分级规则](../../../tools/ci/check_change.py) 归类，历史输出已固定在上面的报告里。复核时先看各组 `changed_artifacts`、`without_level_reference`，再看 `outside_group_only` 和每个输入的 `unchanged_at_level`。所有记录完整也需要检查相应实包、配置和目标场景。仅当有实际预构建交付需要时安排一次综合发行。
