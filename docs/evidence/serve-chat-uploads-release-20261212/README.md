# Chat 历史与分块上传综合发行

本阶段从 rev762 的主包、独立回退包分别还原源码。两包各核对 1,131 个原生输入，纳入相同的 8 个 Chat 与 Uploads 改动。两份源码可移植包分别列出 Git 前置提交和 SHA-256。 [还原结果](restored.json)

在 Thor 的原生 TLS 入口，官方 Node 7.47.0 与 6.34.0 均上传并取回 9,103 字节的原始发行记录。两份主容量各执行一次真实工具请求，再以 JSON 和 SSE 读出工具返回的登记号 762。它们还核对了交错正文与拒答的存储读回、完成上传的重试、外部租户 404 以及文件删除。两份轻容量从已有工具调用历史续答。四组运行共 8 次生成、40 个公开 HTTP 请求，计数包含四个能力查询。 [设备与回收](device.json) · [原始 HTTP](capacity.http.json.gz) · [业务驱动](business.mjs)

第一次尝试在模型加载末段遇到 NVML 采样超时，候选退出，未取得业务结果。第二次沿用同一监控合同，四个配置依次运行，租约完成后采集器已回收，设备原有登记未变。 [各次中止记录](attempts.json) · [通过的租约](lease.json)

原恢复验证器会拒绝将 rev762 的视频资格用于新程序。新资格分别绑定两个可执行文件和四份容量记录，要求新模板与前驱具有相同字段和语义声明，且渲染器摘要匹配已核源码。前驱历史可还原。每份包运行 44 项拒绝反例，覆盖错配的租约、程序、协议、回包、容量及接入程序身份。 [原验证器行为](prior-reader.json) · [主包](primary-verification.json) · [回退包](fallback-verification.json)

从仓库根目录执行 `python3 -IB docs/evidence/serve-chat-uploads-release-20261212/verify.py`，可离线复核真实 HTTP、租约、程序、资格及工具回包。

## 正式服务与消息声明

两份封包在各自的原生管理入口完成 24 个请求、6 次生成，两个官方 SDK 的版本与容量实测时交叉。每个服务都执行了真实工具查询，核对租户隔离并正常停服。此处记录的是实际运行的两个清单。 [受管服务](managed.json) · [对应封包](packages.json)

在设备登记前，只读预检比对了全部 11 份随包 schema。第一版封包遗漏了允许助手混合正文与拒答的独立消息声明；原声明误拒所有 14 个实际 Chat 请求。最终两包修正该声明并同步摘要。14 份原请求通过，28 个角色或拒答字段错误的反例被拒绝。除消息声明及记录其身份的发行元数据外，内层文件逐字节一致，外层只变更嵌套清单摘要。最终两包各自通过原生管理入口的初始化、检查和停止态查询，新增模型启动和 GPU 查询均为 0。 [预检结果](preflight.json) · [实测包与最终包逐项对应](schema-correction.json) · [声明原文](message-schemas.json.gz)

随新包交付的管理器已在两条谱系上验证 rev760 到 rev762 的视频升级。当前登记前驱到候选的显式升级允许保留原容量状态，主包到独立回退包有单独的自动选择资格。执行 `python3 -IB docs/evidence/serve-chat-uploads-release-20261212/verify_delivery.py` 可复核公开回包、受管服务、两包身份和声明修正。 [管理器迁移对照](migrations.json)

通用 `verify-seal` 入口在实际旧主、回退包均识别出遗漏的 `schemas/message.json`，再逐份核对修正包内的 11 份声明。 [实际命令结果](registration/seal-preflight.json)

## 设备登记与交接

rev764 已登记主包和独立回退包。生产状态保留 `STOPPED`，13 份客户与恢复状态相同，停止态登记租约已经释放。复核入口为 `python3 -IB docs/evidence/serve-chat-uploads-release-20261212/registration/verify.py`。24 小时运行入口和冷启动维护计划均通过预检。 [正式登记及操作入口](issued.json) · [停止态租约](registration/lease.json)

只读采样在一个独立 CPU 进程中执行，对象是本次已归档的一份真实版本登记。分析器记录 47.30 秒，其中 42.11 秒在容量资格历史校验内。18 条登记的 72 个容量引用对应 44 份不同文件内容。各函数的包含时间存在重叠。 [归档样本、文件数与调用记录](registration/retention-profile.json)
