# 无存储续调程序化工具

2026-12-20，[#920](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/920)，Thor 原生 L2。
基线 `43a76753d755f0eb9f3b1658ed29d1e92549de4f`。[用户说明](../../APPLICATION_SERVICE.md#程序读取工具返回的视频) ·
[用例源码](../../../tests/server_responses_program_execution_test.cpp) · [验收清单](change-validation.json)。
在受审提交执行 `python3 -IB docs/evidence/serve-program-inline-replay-20261220/verify.py`。

## 重交历史

1. 首次以 `store=false` 获取程序及第一个 `read` 调用。保留原回答条目和顺序。
2. 客户完整重交历史和 TXT、VP9 WebM、尾部文字。程序读取六帧后发出第二个 `read`。
3. 再次重交全部原件及第二次回填。后续调用绑定了程序实际收到的文件内容。
   原版本拿文件描述重新计算身份，拒绝原件。[先导失败](../serve-program-child-video-20261220/README.md)
   和[主线基线](first-link.json)均保留。计数的首版夹具另误传了只用于创建的 `store`，
   [该记录](count-store-link.json)保留。去掉它和 `max_output_tokens` 后，两个入口都在
   `input[4]` 报 `invalid_program_state`。

## 处理和验证

只有后续调用实际依赖先前未准备的文件时，才在本次请求内按原预算准备内联内容。
重查时对原条目做公开格式与归属检查，用内部还原的值核对子调用。复用同一份文件准备继续执行。
不把图片网址、文件网址、新上传 ID 或文档快捷方式作为已验证的先前内容。
已有冻结请求仍须提供原快照。

[原始结果](host.json.gz)包含夹具与原始失败、原用例、构建驱动、审计和最终输出。
[生产输入](sources.json.gz)与[前版](../serve-program-child-video-20261220/limit/native.json)逐项对照，
[本版](native.json)有七个生产输入改变。已核对[链接记录](units-link.json)。

11 项原生回归通过。重交的计数计划包含六帧，执行只返回一次 `6/end/21`，
三轮都不能从持久响应中取回。替换首个结果、修改后续调用 ID 与结果 ID、
提交内部帧、替换为新来源及收紧字节预算均被拒，计数和准备均检查了错误位置。

[参数变化的反例](arguments-link.json)保留了额外失败。起初预期只改第二次调用的参数也会在准备时被拒。
实际调用 ID 绑定原程序、顺序和先前结果。计数不会执行程序，参数是否和执行轨迹一致，
由[原生执行器](../../../src/server/program_vm.cpp)在重放时判断。保持原 ID 换掉参数后，
实际执行返回 400 `invalid_program_state`，没有发布新调用或终态。调用 ID 错配的反例仍要求在准备和计数时拒绝。

交付主线源码，设备 rev794 不变。模型增量由夹具提供，没有运行 GPU 或 HTTP。
本轮覆盖完整重交的内联文件，重建范围内的其他文件仍需有原快照或内联数据。
未验证新外部来源与历史混合、需模型生成摘要的表格或真实供应商。回退用上述基线重编，保留原记录。
