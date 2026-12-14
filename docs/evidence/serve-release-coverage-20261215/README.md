# rev782 到 #623 的源码和随包输入核对

2026-12-15 做了 L1 检查。比较 [rev782 登记来源](../serve-inference-contract-release-20261214/registration/packages.json) 的管理器提交 `9877cbe444` 和 [#623 合入点](base.txt)。两者间的客户端和原生程序另按实物核实。此次没有启动模型、构建双包、改登记或批准迁移。

## 复核结果

旧报告从历史回执中找出已变化的依赖。新增的 `--since-commit` 同时从两个 Git 树取得变化，包含增加、删除、改名两端、执行权限以及测试夹具。不带参数时原输出保持不变。日志和证据目录仍由回执核对，Markdown 与许可证另列。

- [比较记录](review.json.gz)覆盖 12 组交付条件。262 个输入含 40 个新增文件，按路径分级 L1 有 108 个、L2 有 154 个。另有 23 个说明文件。139 个输入未出现在原先按回执差异生成的字段内。
- 最初缺少 4 项同级引用，分别为旧函数转换的 Node 实现、Python 和 Node 测试及共用夹具。补充[原迁移记录](../serve-legacy-migration-20261214/change-validation.json)后 262 项都有同级或更高级别的引用。旧记录的两个 Chat 客户端、任务引擎、任务测试及兼容清单后来改过。针对声明转换、错误批次拒绝、读权限及接管状态补了 [12 项 Python](legacy-python.log) 和 [4 项 Node](legacy-node.log) 检查。未重跑 GPU 任务或把源码工具新增为随包成员。
- 71 份记录的 1,721 个结果引用与原始提交一致。仅 1 份整套输入保持，对应 7 个变化文件。58 份涉及目标清单变动，其中仅清单变动的 3 份为[对象写入](../serve-object-write-budget-20261215/README.md)、[导入预留](../serve-mps-shared-admission-20261215/README.md)、[发行影响分析](../serve-release-impact-20261215/README.md)。前两份的已验源码场景沿用原结果。第三份只描述当时的队列，需要按新提交更新比较。其余记录需按实际依赖判断，不能由逐项引用推断整组通过。
- [双包只读核对](pair.json)每包核对 203 个分发位置。各有 19 处变化，对应 18 个文件。另有 3 份随包声明和 117 个原生或构建输入，共 138 个文件。原生部分有 110 个在协议清单内。另 7 个涉及 CMake、入口和独立媒体进程，包含新增的 `live_worker_limits.h`。即使协议一致，仍须按实际改动核对这些文件。
- [协议预演](../serve-object-write-budget-20261215/preview.json)的两种身份均可复算。回退包保留 3 份评分实现的独立内容。六个方向均待实际新包、已登记包与迁移注册表一同核定。预构建客户需要相关能力时共用一次 L3。

## 后续使用

在完整历史中从冻结点的登记记录取得基线。新发行后应切换为新的登记来源。若原生、客户端与管理器分属不同提交，需用实物清单核对实际差异。

```sh
tip=$(git rev-parse HEAD)
base=$(git show "$tip:docs/serve-master-goals-v2.json" | jq -er .execution_queue.frozen_source_commit)
python3 -IB tools/ci/release_evidence.py --source-commit "$tip" --since-commit "$base" --impact
```

检查 `source_delta.inputs` 中 `references_at_level` 为空的行，再核对 `unchanged_at_level` 为空的行所列回执的其他依赖。不同阶段的验证结果分别保留。删除需要显式移除记录。基线必须为完整祖先提交。

复现归档时，#623 的清单尚未补入迁移记录，使用完整历史和本机登记的两个包执行前两条核对。最后一条可离线检查结果和[18 项工具测试](tests.log)。

```sh
d=docs/evidence/serve-release-coverage-20261215
python3 -IB tools/ci/release_evidence.py --source-commit "$(cat "$d/base.txt")" \
  --since-commit "$(jq -r .base_commit "$d/pair.json")" --impact \
  --supplement docs/evidence/serve-legacy-migration-20261214/change-validation.json
python3 -IB "$d/pair.py"
python3 -IB "$d/verify.py"
```
