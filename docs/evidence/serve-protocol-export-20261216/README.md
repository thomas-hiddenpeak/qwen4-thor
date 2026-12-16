# rev792 后新增协议文件的主备源码核对

本次 L1 使用 #721 合入后的产品提交 `536591e0a6cdb307e9632de73bcd36e4b577dfb8`。预检工具在冻结产品外运行。设备保持 rev792 和停止意图，13 份受保护文件及长稳、R07 交接入口通过只读检查。没有安排综合发行，没有启动模型或签封新包。

## 问题与修复

[会话读取](../serve-conversation-read-memory-20261216/README.md)为 Chat、Responses 和 Conversations 增加了共享头文件 `src/server/stored_read.h`。旧入口要求协议成员变动时分别提供两份清单，却只接受主清单。实际预检退出 1，计划文件为空。

[预检工具](../../../tools/ci/release_preflight.py)的 `plan-native` 新增 `--fallback-sources`。成员不变时原单清单流程仍可用。成员有变化时，必须同时提供从回退候选独立生成的 CMake 清单。工具从登记包和两个父提交取得旧文件及角色差异，核对两份新清单的全部公共增删改、回退专有内容和冻结源码。仍在导出中的旧输入不可从清单中消失。新增的服务或文本目录顶层 C++ 文件也不能被两份清单同时漏掉。若需改变角色原有差异，须分别审核两棵候选树，不能用此参数放行。

## 实测与保留事项

| 检查 | 结果 |
|---|---|
| 源码和文件模式 | [两个实际父提交](native-plan.json)各自派生一个临时直接后继，逐一核对导出的 5,867 个文件。74 项变化包含 21 个生产头文件及源文件，9 个测试和 44 个构建或工具目录文件。未移动任何发行引用。 |
| 协议 | 分别在临时目录执行两次仅生成身份的 CMake 配置。1,152 项增加到 1,153 项，新增 1 项、改动 20 项。主清单与 #721 实机候选逐字节相同。[回退清单](fallback-sources.json.gz)保留评测实现的三个专有文件。 |
| 反例 | 44 项预检单测通过。[6 组错误清单](negative.json)全部被拒。主源码漏头文件、回退源码覆盖专有文件的[两组错误提交](projection.json)也未通过。 |
| 历史输入 | 从 rev792 的产品来源 `74e3915e4` 比对 80 项非文档输入。79 项可找到同级或更高级别的引用，另 1 项为动态目标台账。14 份 L1、12 份 L2 回执的原观察均未变。只有 5 份的全部依赖一致，另外 21 份需要按变动复核。文件有引用仍需判断实际行为覆盖。 |
| 随包 | 每个角色对比 203 个文件，更新 5 个客户端文件及恢复管理的 `profile_migration.py`。两份旧包按旧声明校验通过，按候选的应用、Completion 请求、消息和 OpenAPI 声明校验均拒绝。[独立客户端](client.json)的 8 个文件已核验，可单独使用。 |
| 正式切换 | 两个协议均变化，旧主备各两档容量资格不可直接沿用。两角色都要验证 v1 和 v2 挂起程序及回退，当前 rev792 无法读取 v2。项目任务的六个迁移方向仍需真实新包验收，本次没有授予迁移许可。 |

## 离线复核与重用

运行 `python3 -IB docs/evidence/serve-protocol-export-20261216/verify.py` 可核对已保存的结果。原始日志和演练脚本在 `checks.json.gz`，变动清单和来源关联在 `review.json.gz`。预检只核对清单内容，不能凭一份手工拼出的 JSON 证明 CMake 实际执行。应从主、备各自冻结的候选树配置 CMake，把各自生成的 `generated/q4t/server/chat_protocol_sources.json` 分别传入。

~~~sh
reg=docs/evidence/serve-storage-guard-release-20261216
prev=build/serve-storage-guard-release-20261216
python3 -IB tools/ci/release_preflight.py plan-native \
  --registration "$reg/issued.json" --packages "$reg/registration/packages.json" \
  --primary-repository "$prev/primary/restored.git" \
  --fallback-repository "$prev/fallback/restored.git" \
  --source-commit "$REVIEWED_PRODUCT" --sources "$PRIMARY_SOURCES" \
  --fallback-sources "$FALLBACK_SOURCES" > build/native-review.json
python3 -IB tools/ci/release_preflight.py verify-native \
  --plan build/native-review.json --plan-sha256 "$REVIEWED_SHA256" \
  --role "$ROLE" --repository "$ROLE_REPOSITORY" --commit "$ROLE_COMMIT" \
  --export-root "$ROLE_EXPORT"
~~~

分别用 `primary`、`fallback` 的仓库、提交和实际导出目录核对已审核的计划摘要。产品提交变化时重新计算差异。到需要随包交付时再集中安排 L3。源码、独立客户端和发行准备可并行。新包业务和回退依赖实际构建，登记依赖签封、阶段 CI、真实业务和可回退证据。
