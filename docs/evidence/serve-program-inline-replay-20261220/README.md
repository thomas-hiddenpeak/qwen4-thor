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
对原条目做公开格式与归属检查，用内部还原的值核对子调用。复用同一份文件准备继续执行。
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
本轮覆盖完整重交的内联文件和新上传文件，早先已被程序读取的文件仍需快照或内联数据。
未验证新远程来源与历史混合、需模型生成摘要的表格或真实供应商。回退用上述基线重编，保留原记录。

## 复审及新增文件

[#922 的独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/922#pullrequestreview-6425767088)
发现两项回归及一项原有的异常处理问题。并入 [#923](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/923)
的实测，一并在本 PR 处理。[完整回执](review/host.json.gz)和[程序身份](review/native.json)包含以下对照。

| 场景 | [主线基线](review/base-link.json) | [首版候选](review/first-link.json) | [修复后](review/units-link.json) |
|---|---|---|---|
| 内联 PNG 后接上传 TXT | 计数和准备均通过 | 误拒新文件 | 两者通过，唯一结果 `1/true` |
| 内联视频及文字后接上传 TXT | 错误拒绝原调用身份 | 错误拒绝新文件 | 两者通过，唯一结果 `4/true` |
| 先读 1,638,400 个反斜杠，再读 1,572,864 个普通字符 | 通过 | 混算快照展开与原始 Base64 后误拒 | 通过，第二份改为 2 MiB 后按真实展开上限拒绝 |
| 捕获参数错配并再次调用工具 | 未另测 | 发布了终态 | 保留最初错配，返回 400 且未发布 |

先前工具结果按实际被读取的顺序在本地准备。新工具结果在归属、工具与输出合同检查后读取。
视频分支六字节 TXT、996 字节 WebM、16 字节上传 TXT 刚好用完 1,018 字节预算。
缩小一字节时两个入口均返回 413。缺失和其他客户的文件均返回 404，定位至本次文件 ID。
同时替换更早的结果时，先在 `input[4]` 返回 400。

[另一次断言失败](review/parts-link.json)原样保留。视频生成元数据与帧组两个片段，
加首尾文字总共四个。纠正原来按三个片段核对的夹具后，十三项通过。没有修改返回内容。

## 重交参数上限

[#922 复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/922#pullrequestreview-6425796524)
指出超长参数可能在执行器比较轨迹前就提前结束。保留调用 ID 后将参数改为 131,073 字节，
[修复前](size/first-link.json)准备、计数和执行均返回 200，发布了错误终态。
入口与工作进程现共用 128 KiB 参数上限。[实际程序](size/native.json)发出正好 131,072 字节
的参数，完整重交仍可继续并得到 `6/end/21`。再多一字节时，生成和计数均在准备时返回
400 并指向 `input[4].arguments`。[最终链接](size/units-link.json)及
[原始回执](size/host.json.gz)保留十三项通过结果。
