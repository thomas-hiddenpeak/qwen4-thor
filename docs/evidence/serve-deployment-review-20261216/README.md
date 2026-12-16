# rev790 后的两组交付范围与源码预检

2026-12-16 冻结产品提交 `74e3915e4a97b98e4b81a9efd5ce455768da8d4a`，对应合入 #695 的主线。这里只做 L1 离线发行准备。新增预检工具在冻结产品之外运行。没有启动模型、签封、变更登记或授予项目任务的迁移许可。rev790 仍停止。

## 为什么需要两个来源

已发行的两个原生程序各有自己的 Git 父提交。协议清单覆盖每个角色的 1,152 个输入，更新其中 18 项。只按这份清单复制会漏掉 `include/q4t/quant/moe_gemm.h`。单用主线树替换回退还会覆盖三个独立的 Evals 实现文件。新工具直接从两个登记包读取真实父提交，再对照各自恢复的 Git 对象、冻结提交、文件模式和内容摘要。

| 核对项 | 结果与后续 |
|---|---|
| 原生构建导出范围 | 每个角色从 5,858 到 5,864 个文件。61 条变化包含 19 个生产源码、8 个测试和 34 个工具目录文件。完整根目录见[冻结清单](native-plan.json)。工具目录含文档和测试，不等同于随包模块 |
| 模拟导出 | 两个父提交各在独立的临时 Git 对象库生成一个直接后继。两次独立 CMake 配置均与预计协议一致。主包遗漏量化头文件和回退包覆盖三个专有文件的反例均被拒绝。见[比对明细](projection.json) |
| 随包内容 | 每个角色逐一对比 203 个分发文件，应更新 5 个客户端文件。应用、消息和 OpenAPI 三份声明另行更新。原生源码相对父提交多出的恢复规则已在 rev790 管理程序中交付。独立包 8 个文件[核验通过](client.json) |
| 容量与业务 | 两个协议均变化。原先主备两包各两档容量资格均不能直接沿用。六个只读项目任务方向仍需核对实际新包、业务续读与回退，未改注册表 |
| 已核证据 | 两组共 10 + 5 份回执，补入主机合同、项目任务迁移及结构化输出诊断三项。11 份 L1、7 份 L2 中，3 份全部输入相同，另 15 份存在变化。没有原始证据文件被改写。相同身份只允许按原用途考虑复用 |

从 rev790 阶段提交 `be9890505ec296682db4760ad66ebe03a7000b4d` 到产品提交有 64 项非文档输入变化。62 项有同级别的当前输入引用，仍需逐项判断行为覆盖。其余两项是动态总队列与独立客户端提取工具的测试文件。本轮核对了冻结队列的来源、两组回执和三份补充输入，提取工具 8 项合同通过。预检 36 项合同通过。完整输入变动及分发计划保存在 `review.json.gz`，预检程序、演练驱动及日志可结合 `checks.json.gz` 和 [L1 回执](change-validation.json)离线复核。

## 执行方式

从仓库根目录执行离线回放。历史回执不需要重新启动模型。

~~~sh
python3 -IB docs/evidence/serve-deployment-review-20261216/verify.py
~~~

重新准备时，先从相应登记发行恢复两棵原生 Git 对象库。用冻结的主源码配置 CMake，取得其生成的 `chat_protocol_sources.json`。以下示例使用本机保留的对象库，环境变量 `PRIMARY_SOURCES` 指向生成清单。审核输出中的完整路径、父提交、文件模式、移除项、角色差异和输入摘要。构造各自候选后，分别核对两个实际提交。下例核对主角色，回退角色须同时改用它自己的库、提交和角色名。

~~~sh
reg=docs/evidence/serve-responses-group-20261215
prev=build/serve-responses-group-20261215
python3 -IB tools/ci/release_preflight.py plan-native \
  --registration "$reg/issued.json" --packages "$reg/registration/packages.json" \
  --primary-repository "$prev/primary/restored.git" \
  --fallback-repository "$prev/fallback/restored.git" \
  --source-commit 74e3915e4a97b98e4b81a9efd5ce455768da8d4a \
  --sources "$PRIMARY_SOURCES" > build/native-review.json
python3 -IB tools/ci/release_preflight.py verify-native \
  --plan build/native-review.json --plan-sha256 "$REVIEWED_SHA256" \
  --role primary --repository "$CANDIDATE_REPOSITORY" --commit "$CANDIDATE_COMMIT"
~~~

`REVIEWED_SHA256` 来自独立审核的计划。工具检查指定导出根下的完整文件集合和直接父提交。其余位置的文档、外部资产、工作区未提交改动和实际二进制均不在该检查内。构建仍须从已核对的提交导出，签封后再核对两包身份。协议成员集合变化、角色专有文件被改动，或角色之间存在清单外差异时，须独立审查两棵候选源码。此时不能套用公共增量。

## 有限排期

1. 源码与独立包核对已完成。其他研发可继续，后续提交不自动加入本轮产品范围。
2. 需要随包更新的两个条件共用一次 L3。预留半天至一个工作日，按具备构建空间和设备窗口估算。两角色构建、受影响合同、阶段 CI 和客户端准备可并行。真实容量及工具回填、展开准入、存储确认、下载隔离、停机结算依赖实际程序。GPU 检查按租约互斥执行。
3. 两包签封后核对六向续读、受管服务与回退。登记依赖合并保护、阶段 CI、完整证据、停止状态和独立可回退包。保留七个外部或专项任务。没有把独占冷启动、实际重启或用户长稳作为普通源码开发的前提。
