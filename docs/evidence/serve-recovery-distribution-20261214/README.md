# rev782 之后的综合发行输入核对

2026-12-14 将 [主线提交](base.txt) 作为下一批比对基准。L1 只读检查通过。两份已登记包继续保持原样，没有启动模型、构建新包或变更部署。实际发行时间未定。

## 能够复用哪些记录

- [历史输入核对](impact.json)覆盖交付队列 11 个条件的 26 份回执，逐份从最后改动回执的 Git 提交核对 948 项输入、369 项结果引用。49 个不同输入在冻结点已变更，历史产物内容均未变。仅 Assistants 流回执的整套输入与冻结点完全相同。
- 其中旧式函数验收驱动和共用探针构建器在原 26 份回执里均无当前文件摘要。[共享探针回执](../serve-shared-contract-probe-20261214/change-validation.json)提供这两项的来源。补入后共核对 1,009 项输入和 374 项产物引用。每个变化的文件都有一份或多份相符记录。逐文件引用只用于定位相关验证，不能拼接成整套通过结论。输入变化需核对影响并按风险补验。
- [双包实物核对](freeze.json)按登记清单读取引擎和两侧模块，逐包确认 203 个位置。首次错用原生批次提交作管理器基准，两份包均只有 profile_live_reuse.py、profile_migration.py 不符，保留为反例。改按[实际登记的管理器提交](../serve-inference-contract-release-20261214/registration/packages.json)后全部匹配。
- [分发预演](distribution-plan.json)中每包 19 个位置变化，包括 5 份客户端与 14 处管理模块，其中 gpu_exclusive.py 有两份。旧包按新计划校验均恰好拒绝这 19 处。另有 11 份 schema 中的 message 与 openapi 变化。两包各自 1,152 项原生输入有 13 项变化，回退包原有三份评分实现差异保留。合计 33 个不同源码或声明文件都有冻结内容对应的证据入口。
- 主包推算的协议摘要与 [MKV 实机候选](../serve-matroska-input-20261214/native.json)相同。回退包仅推算了输入摘要。两份压缩清单按各自已登记的原文摘要解压核对。没有推断新引擎二进制、协议迁移许可或设备资格。

## 执行与后续

完整历史仓库中用下列命令核对，历史脚本不会被执行。最后一条依赖本机两份只读包及冻结点的声明。合并检查使用 [离线复核](verify.py) 和[八项单测](unit.log)，不需要设备或完整 Git 历史。

```sh
d=docs/evidence/serve-recovery-distribution-20261214
python3 -IB tools/ci/release_evidence.py --source-commit "$(cat "$d/base.txt")" \
  --supplement docs/evidence/serve-shared-contract-probe-20261214/change-validation.json
python3 -IB "$d/verify.py"
python3 -IB "$d/freeze.py"
```

L1 局部差异按触及的客户端与协议合同补验。L2 在实际目标包复核工具回填、流式终态、原生输入和自适应控制器的恢复组合。R07 整机维护另等用户窗口。L3 在需要随包能力的综合发行时统一核验双包、协议迁移、受管业务、独立回退和停机登记。若进入发行前源码有变化，重新生成差异，仅复用未受影响的验收。历史条件与外部待办保留在[交付队列](../../DELIVERY_QUEUE_2026-12-12.md)。
