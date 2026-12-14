# 增量发行中的可选媒体程序

2026-12-14，Q01、Q02、R08，L1 发行工具合同。本次没有封包、设备登记、模型启动或 GPU 占用。

## 已冻结的输入

采用 [32be76bee](base.txt) 的分发源码和[实测媒体程序摘要](../serve-live-address-space-20261214/candidate.json)。只有需要这批可选程序的发行使用扩展的 [v2 计划](plan.json)。原有 v1 计划继续按已审定的客户端和管理模块范围检查。旧工具遇到 v2 会拒绝，避免忽略该组要求。

- [真实读回](observed.json)再次核对 rev782 主备包的 203 个分发位置。每包 19 处与审定提交不同。与 11 组条件时的[分发预演](../serve-recovery-distribution-20261214/distribution-plan.json)相比，仅 Responses 的 Python、Node、TypeScript 三份文件更换目标内容。11 组后的实时内存保护作为第 12 组保留。
- 三个可执行程序单独比对。两包均匹配原回环通话时的程序。将预期切换到新限制对应的程序时，两包均被拒绝。已逐个读取本机三个构建文件，均匹配新摘要。真实新包仍待综合发行。不能将单独重建的文件替换进正在使用的包。
- 重新核对 1,152 项原生协议输入，复算结果与[已审定迁移预演](../serve-memory-observation-20261214/preview.json)相同。六个方向仍需用真实的四份包和届时的许可登记完成资格检查。该预演没有授予迁移许可。
- [32 项测试](unit.log)含七项媒体合同。对照包含声明和字节自洽的旧版、遗漏、替换、不可执行、符号链接、错误的引擎、变更的验收记录和计划版本。运行 `python3 -IB docs/evidence/serve-live-distribution-20261214/verify.py` 可在本提交核对记录。

## 使用方法

只在交付本组媒体能力时选择审定记录。以下命令从冻结的 Git 对象读取媒体摘要，允许工作区没有展开该文件。

```sh
p=docs/evidence/serve-live-distribution-20261214
r=docs/evidence/serve-inference-contract-release-20261214
python3 -IB tools/ci/release_preflight.py plan-distribution \
  --registration "$r/issued.json" --packages "$r/registration/packages.json" \
  --source-commit "$(cat "$p/base.txt")" \
  --live-worker-record docs/evidence/serve-live-address-space-20261214/candidate.json \
  > build/live-distribution.json
cmp build/live-distribution.json "$p/plan.json"
```

实际签封后对主、备包各执行一次。仅在输入仍然对应该冻结点时使用下列计划。若分发源码或程序内容变化，先复核相应改动并生成新的计划和摘要。每个角色的媒体程序必须与自己的引擎及验收决定匹配。

```sh
python3 -IB tools/ci/release_preflight.py verify-seal \
  --package "$BUNDLE" --manifest-sha256 "$MANIFEST_SHA256" --docs "$FROZEN_DOCS" \
  --distribution-plan "$p/plan.json" --role "$ROLE" \
  --plan-sha256 33a80f844e294bb79c47b751aa046209aacdc9206c4eee9c6ae27eea2955ae8e
```

[读回驱动](capture.py)的唯一参数为已构建、经审定的三个媒体程序所在目录。在本机保存为 `build/serve-live-address-space-20261214/out`。驱动要求原登记包、完整 Git 对象和匹配的源码。签封后的受管业务、实际双包回退与设备登记按同一次综合发行安排。
