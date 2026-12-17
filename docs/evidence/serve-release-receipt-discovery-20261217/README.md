# 从发行基线发现验收回执

[只读核对工具](../../../tools/ci/release_evidence.py)可把两个固定提交之间新增、修改的 `docs/evidence/**/change-validation.json` 纳入同一份报告。仓库需有完整 Git 历史，可以使用稀疏工作区。复现本次对照可在仓库根执行以下命令。

~~~sh
python3 -IB tools/ci/release_evidence.py \
  --since-commit 389545e93ecaf46113274932813be566398f22e1 \
  --source-commit 8402c5d00bf8a2fdb534b5837d02592b2c6aea78 \
  --discover-receipts --impact
~~~

- `source_delta.receipts` 分别列出新增、修改和删除的路径。移动按删除和新增处理。已删回执不再提供引用，显式要求的回执缺失时核对仍失败。两端都没有或两端完全一样的中间版本不在此差异里。
- 与区间无关的旧回执仍可用 `--supplement` 或交付队列指定。指定路径和部署条件独立保留。省略 `--discover-receipts` 时沿用原来只核对明确列出路径的做法。
- `impact.source_inputs` 按项目路径级别分组。`unchanged_receipt` 至少有一份符合级别且全部已记录输入、产物和模式一致的回执。`reference_only` 只有文件匹配，关联输入发生过变化。`without_level_reference` 需要单独排查。文件匹配无法证明行为覆盖，也不会批准发行或降低原有门槛。
- 工具不执行历史脚本、构建、启动模型或登记设备。继续人工检查回执的适用范围、未列出的依赖和新接口组合。

## 2026-12-17 核对 rev794 至 #804

[手工列出的十份回执](manual-paths.txt)在 #804 的提交和合入主线后有同一棵 Git 树。只查交付条件找到 1 份，42 个变更输入中 24 个有同级引用。自动发现得到 10 份，逐条结果及文件引用与手工列出一致。4 份全部记录保持一致，6 份有输入变化，未发现验收产物被替换。42 个输入中 16 个有整份未变回执，25 个仅有文件级引用，剩余 1 个是交付目标清单，仍按交接检查单独核对。[三份报告](reports.json.gz)保留相应版本号和文件摘要。

唯一部署条件仍为[文件写入查回](../serve-file-recovery-20261217/README.md)。该回执有三个输入发生变化。用 [compare.py](compare.py) 逐项对照 #801 和 #804，两份 JSON 只新增已存 Chat 两种列表的 `x-q4t-stored-page`，生成器只新增对应一行。[逐项记录](definitions.json)支持复用文件接口未变部分的业务验证。跨包查回、冲突、回退及实际交付另需综合发行。rev794 主备包均未提供文件写入查回。

[23 项合同](units.log)含嵌套目录、移动、删除、模式改变、失效原始摘要、替换结果、符号链接及级别不足的反例。`python3 -IB docs/evidence/serve-release-receipt-discovery-20261217/verify.py` 可复核本次归档。
