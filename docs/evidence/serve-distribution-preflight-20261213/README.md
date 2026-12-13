# rev776 后的综合发行输入

本轮冻结长工具流心跳、程序化工具客户端和可选宿主定时器清理，共用产品提交 `721c4a561e3542fc789ef311499a7a195208e0d6`。原有心跳实机、六版 SDK 和宿主恢复证据分别复用。设备登记仍为 rev776、STOPPED，核对前后 13 份业务状态文件摘要相同。本轮模型启动次数为 0。 [心跳](../serve-response-idle-20261213/README.md) · [客户端](../serve-program-tool-contract-20261213/README.md) · [宿主恢复](../serve-host-trigger-removal-20261213/README.md)

## 预构建包采用哪些文件

原签封预检在两份实包上均通过 11 份 schema。新预检同时核对每包的 13 个客户端文件、170 个服务模块和引擎内的 20 份模块副本。用原发行提交读回，每包 203 项匹配。用本轮目标提交读回，两包均精确拒绝以下 4 个旧文件。原回包可按文件名查看。 [设备读回](readback.json) · [双包冻结清单](distribution-plan.json)

| 随包位置 | 本轮采用的实现 |
|---|---|
| `engine/clients/tools/serve_responses/{compact_client.py,program_client.py,stream_client.d.mts}` | 读取旧版与新版 SDK 的工具命名空间、父调用和返回类型 |
| `source/tools/serve_recovery/host_systemd.py` | 定时器文件提前丢失或卸载中断后仍可完成清理 |

准备清单的输入是已登记的两份清单摘要及完整 Git 提交。成员集合来自各自的前版实包，目标字节来自指定提交中的普通文件，可在旧包仍服务时提前生成。签封时传入所审清单的 SHA-256 与包的角色。独立模块副本、增删成员、未声明的文件以及候选继承的引擎发行身份分别核对。直接升级沿用原成员集合；有意变更文件集合的发行需要审查其新清单。16 项 CPU 合同含同名文件的两层副本、删除整个 SDK 声明、交换角色和包内文件被改动的反例。 [定向合同](unittest.log) · [预检工具](../../../tools/ci/release_preflight.py)

```sh
release=docs/evidence/serve-integrated-recovery-release-20261213
scope=docs/evidence/serve-distribution-preflight-20261213
python3 -IB tools/ci/release_preflight.py plan-distribution \
  --registration "$release/issued.json" --packages "$release/registration/packages.json" \
  --source-commit 721c4a561e3542fc789ef311499a7a195208e0d6 > build/next-distribution.json
cmp build/next-distribution.json "$scope/distribution-plan.json"
python3 -IB tools/ci/release_preflight.py verify-seal \
  --package "$candidate_package" --manifest-sha256 "$candidate_manifest_sha256" \
  --docs docs --distribution-plan "$scope/distribution-plan.json" \
  --plan-sha256 "$reviewed_plan_sha256" --role "$package_role"
```

`candidate_package`、`candidate_manifest_sha256` 和 `package_role` 取同一角色的候选记录。当前 `reviewed_plan_sha256` 在设备读回的 `next_plan_sha256` 字段。阶段资格如果更新了随包资格读取器，应从经审的新提交刷新清单，核对相对本轮清单的差异，再签封。

## 原生来源及后续资格

沿旧工作区恢复时，Git 曾因嵌套过深忽略更早的对象库。两份新 bundle 各只要求一个已并入主线的提交。Thor 上用只公布该主线锚点的本地 Git 源，各做了一次深度 1 的独立获取。接收库没有对象替代路径。导入后禁止 Git 额外取数，成功检出两个候选及正确的 rev776 直接父提交，逐一核对各 1,151 个协议输入和会话回归测试文件。 [初次诊断](initial-git.log.gz) · [CMake、源码恢复与程序比对](native.json)

| 角色 | 主线锚点 | 恢复出的候选源码 | 自锚点保留的提交 |
|---|---|---|---|
| 主包 | `7b5f30823` | `effd87e6c` | 13 [源码包](primary-source.bundle) |
| 独立回退 | `7dd9d484d` | `6d49e8333` | 29 [源码包](fallback-source.bundle) |

在含相应锚点的完整主线克隆中，可用 `git bundle verify <源码包>` 后执行 `git fetch <源码包> refs/heads/rev776-stream-primary`，再用 `git rev-parse FETCH_HEAD FETCH_HEAD^` 核对候选及直接父提交。回退包使用 `refs/heads/rev776-stream-fallback`。两条线上只有 `src/server/http_response.cpp` 改变协议摘要，配套更改 `tests/server_http_session_test.cpp`。回退包在 `eval_model_grading.cpp`、`eval_model_grading.h` 和 `eval_runs.cpp` 中的原有评分实现完整保留。

主包源码的 CMake 协议摘要与已经完成 139 秒 HTTPS 工具业务的候选一致。该实机程序在核对的 33 个构建选项中有一处与发行配置不同，即 `Q4T_BUILD_TESTS=ON`，发行配置为 `OFF`。回退侧本轮只配置并校验源码。正式交接要绑定实际生成的两个 ELF、受影响的业务及容量资格、阶段 CI 和停止态登记。可在本次交接提交的干净检出中执行 `python3 -IB docs/evidence/serve-distribution-preflight-20261213/verify.py` 离线核对本轮回执。
