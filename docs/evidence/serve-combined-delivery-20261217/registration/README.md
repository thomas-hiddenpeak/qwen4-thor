# rev794 停止态登记与回退

rev794 已登记，设备保持停止。主包 `6ae09ff54976`，同批回退包 `126c029f02a1`。两包均支持写入结果查回、程序工具调用方约束和新版挂起状态。已有 v2 状态时只能在这对包之间回退，不能降回 rev792。

[资格阶段](../README.md)按风险合并了[三组来源](conditions.json)，共 93 份回执。其中包含 rev792 后的 31 份独立客户端回执。登记前按[冻结清单](queue-before.json)核对[主备差异](condition-match.json)，登记后结合[设备回执](../issued.json)重算。七个 Chat 和 Responses 读端文件与独立版 `4a8a30dfd0f3` 的[逐文件摘要](../../serve-recovered-item-identity-20261217/readback.json)相同。另核对了[独立回退实现](packages.json)和[运维文件](operator-sources.json)。

## 业务与交接

常规与轻量两档共 52 条 TLS 请求、14 次生成。封包后另有 38 条请求、6 次生成，验证两次跨包工具接续和四类已存结果查回。六次中断任务通过 12 条 TLS Chat 续答，每次只读一次项目资料。受管服务两次启动、8 条请求、4 次生成。登记本身未启动模型，13 份受保护记录未变。

- [实机续答和工具](../../serve-combined-continuity-20261217/README.md)在登记前查询到当时实际的 792，正文保留。已安装主备的[协议摘要和六向许可](installed-task-transitions.json)与封包时相同。旧任务仍要求用户身份、模型、预算及原状态一致，按许可显式迁移。
- [受管回退](managed.json)在隔离回环入口执行。[六版 SDK](project-stream-sdks.json)分别回放完整流、中断恢复和调用前检查，合计 20 次分派、20 次完整流、20 次恢复流和 100 项反例。回放不新增推理。
- [空资源域复核](installed-resource.json)未启动模型。R07 按用户决定只交接计划，未限制其他进程的 GPU 访问。[长稳入口](operator-readback.json)仅执行检查，用户另行安排 24 小时运行。
- 231 个方法中，217 个成功码声明与参考完全一致。另有两项 Evals 创建首次返回 201，凭原键查回返回 200。12 个媒体及来源方法仍待后端，不能从声明推断所有业务兼容。私有供应商、R07 冷启动、R08 物理内存硬上限、R09 宿主重启、语音听感和用户长稳保留。语法单步超时仍待自然复现，保留 2 秒上限和原始 503。 [逐项核对](../../serve-combined-continuity-20261217/success-audit.json.gz)保留首次精确比对发现的差异。两个扩展均要求正确的操作键和租户身份。

## 用时与复核

[阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/50005401522/job/154141543030) 用时 37.9 分钟，4,499 项合同通过，无失败和跳过。受管业务和任务迁移中有 11.2 分钟与 CI 重叠。登记租约 47.7 分钟，从容量验收到登记共 113.6 分钟。按相邻回执的写入时间估算，归档版本用时 4.4 分钟，发布事务 24.3 分钟。间隔包括校验和等待。 [各项回执时刻](registration-intervals.json)可用于下一次排期。

综合发行的阶段 CI 绑定管理程序合入点 `389545e93`。本提交复核现有 L2 证据，不重跑阶段 CI。仓库根目录运行以下命令只读取证据。

```sh
python3 -IB docs/evidence/serve-combined-delivery-20261217/registration/verify_handoff.py
```
