# Responses 工具调用的身份和参数

2026-12-14 · L1 通过。范围为 Python、Node 源码读取器和相应回归。没有运行模型或工具，没有改动原生执行、持久化、Chat 任务或设备发行。

## 发现和修复

[主线与随包结果](before.json)核对了 `f022f9886` 和 rev780 主包、回退包的 Python 与 Node 读取器。原实现核对了响应 ID、状态和事件序号。在序号完全连续时，替换参数、调换命名空间或修改程序归属都能到达应用。三条路径均接受了测试中的 32 个错误样本。

带原请求非空 `tools` 的读取器现在核对函数和自定义工具。通过 `output_index` 关联并行调用，比较输出项 ID、`call_id`、类型、名称、命名空间、异步标志和程序归属。流中参数片段与完成事件、输出项、最终资源必须一致。JSON 及历史查询同样拒绝重复调用 ID、缺失程序归属和终态未完成的调用。截断、失败和取消仍按原状态交给应用。完整工具流核验前，游标保留在未核验部分之前。

## 原始材料与定向验证

[样本构造](cases.py)包含九份原生记录。六份来自既有业务，包括[同名函数和自定义工具及截断](../serve-tool-identity-business-20261112/README.md)、[程序化子调用](../serve-programmatic-business-20261113/README.md)和[带审核的项目记录读取](../serve-moderation-business-20261110/decision.json)。原始命名空间函数及自定义工具调用的 `call_id` 已与两份回填请求核对。三份原生 CPU 记录覆盖[异步调用](../serve-async-tools-cpu-20261113/README.md)和[并行混合输出](../serve-responses-core-20261108/cpu-output-01/responses/tools.wire)。混合输出使用测试声明启用校验，保留原回包。

[源码记录](after.json)共 44 组，Python 同步、异步及 Node 均接受 12 组，拒绝 32 组。八条流的 128 个位置分别验证了连接中断后从保存位置恢复、从外部指定的后缀进入和正常耗尽后只查一次同 ID。后缀只能核对实际接收到的字段和片段，不能证明被跳过的事件。程序化工具首帧可以带完整输入，旧版参数结束帧可以没有名称，自定义工具可能没有状态字段。

[四版 Python 和两版 Node](sdk.json)各用 SDK 的 GET 传输读取九份原件、一次局部流补查和九个反例，按调用 ID 对照。传输使用本地原始字节，没有网络请求。27 项 Python、24 项 Node 单元测试通过，另复核同日 39 项审核和 36 项语音回归。TS 声明只改请求说明，沿用上一组编译结果。

[调用示例](../../../tools/serve_responses/README.md#function-and-custom-tool-results)要求应用在完整终态后按工具合同校验参数、授权及去重。读取器不会自动执行工具，也无法验证服务端一贯返回的参数是否符合调用者的真实意图。仅使用随包读取器的部署待下一次综合发行。

在仓库根目录执行 `python3 -IB docs/evidence/serve-response-call-identity-20261214/verify.py` 可重放本组原始事件、反例和断流检查并核对 SDK 结果。若需重建六版 SDK 记录，将本地安装计划 JSON 路径传给 [sdk.py](sdk.py)，同日[语音读取](../serve-response-audio-reader-20261214/README.md)使用相同版本。
