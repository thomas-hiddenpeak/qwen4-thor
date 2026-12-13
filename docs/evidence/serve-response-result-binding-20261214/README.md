# Responses 函数结果的唯一关联

2026-12-14，A07、A08、A11、A12、Q01、Q02。原生关联及持久化按 L2 验证，错误字段位置与 SDK 按 L1 验证。设备保留 rev780。

## 应用接入

建议保存原始函数调用并显式回传 `call_id`，特别是并行和异步场景。[Responses 请求说明](https://developers.openai.com/api/reference/resources/responses/methods/create)允许 `function_call_output.call_id` 缺省或为 `null`。[函数调用指南](https://developers.openai.com/api/docs/guides/function-calling)展示了按原 ID 回填多个结果的方式。文档没有规定如何消解歧义。以下是 q4t 的本地规则。

- 仅考虑同一授权历史中此前已完整生成、仍待回填的函数。按提交顺序消费。指定的工具名和命名空间均须匹配。程序子调用还要匹配父调用，省略调用方只查直接调用。
- 只有一个候选时才补 ID。没有候选或同名候选仍有多个时，返回 400 并定位到本次提交的 `input[i].call_id` 或 `items[i].call_id`。显式空字符串、非法 ID、自定义工具及其他工具不启用此规则。
- 关联在写入会话和冻结后台输入前完成。复用已存输出的条目 ID 时，先按客户归属取回原目标并比较内容。调用发起时的 `output_schema` 仍生效。业务应用负责工具授权和幂等，不能把唯一匹配当作工具已执行的证明。

## 验证结果

[修复前](before-tests.log)的 3 项均失败。[首轮](initial-after-tests.log)通过 76 项，另一个反例同时包含错误 ID 和后续歧义，拒绝发生在第二处。已隔离两种输入并增加父调用、异步和位置检查。[最后 6 项](after-tests.log)全部通过，合计 80 个不同用例。状态验证使用真实对象存储、重开、后台冻结和恢复。

一次严格 [GPU 租约](lease.json)下启动 1 次隔离实例。19 个原生 TLS 请求中，11 次成功、5 次按预期返回 400、3 次跨租户访问返回 404。实际执行 1 次 `read_project_record`，读取 [模型文档](../../MODEL.md) 的前 3 行。显式 ID、省略和空值均计 562 个输入 token。省略 ID 的 JSON 和传空值的 SSE 都准确返回标题与引用，历史读取保留同一个原始调用 ID。会话中同名函数先按命名空间消歧，第二项绑定剩余调用。歧义请求未写入任何结果。[请求](requests.json.gz) · [响应](http.json.gz) · [退出与保护文件](result.json) · [55 次监控采样](nvml.jsonl.gz)

实机[候选](device-build.json)还暴露了两处路径偏移。错误 ID 和不合格结果均已拒绝，但返回了含历史的下标 2。[最终源码](native-build.json)只多改了 `responses_execution.cpp` 的错误位置映射。已在 Thor 直接走创建和计数入口，验证下标 0、1 及引用条目。这一处未再启动模型，保留首次 HTTP 错误原件。六个 [SDK](sdk.json) 通过本地传输读取这组回包，并逐项校验实际发送的 JSON。没有调用云端。轮询不能排除短于采样间隔的干扰。

## 部署与恢复

[两份已登记包](baseline.json)的二进制及清单摘要与登记一致。两份编译输入中的 6 个相关源文件均与修复前一致。复现使用前一源码引擎的原生库，没有分别启动两包。rev780 继续显式回传原 ID，省略空的可选选择字段。必须接收无 ID 回填的预构建部署随下一次综合发行交付。

[协议输入及差异](records.tar.gz)复用[上次审核](../serve-task-media-upgrade-20261214/README.md)。本次只为主名只读 Chat 项目任务登记从 rev780、名称发现和 WebM 三个协议到最终源码的精确有向升级。各 9 项定向检查，另用 [#541 运行器](source-history.tar.gz) 写出 4 种 SQLite 状态后验证快照和升级。已存工具结果无重复读取，未知状态保持不变。迁移组使用本地测试传输，不把 Responses 会话、别名或未登记版本纳入许可。[结果](contracts.json) · [用法](../../../tools/project_tasks/README.md)

在本次提交的根目录运行 `python3 -IB docs/evidence/serve-response-result-binding-20261214/verify.py` 可离线复核。
