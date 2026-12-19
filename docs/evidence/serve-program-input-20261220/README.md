# 程序化工具续答的客户端错误位置

2026-12-20，[#917](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/917)，
基线 `d4ac424f8a1c2bb15bc5c9332c33c0155e4bf1a6`。Thor 主机 L2。使用见[应用手册](../../APPLICATION_SERVICE.md#responses-并行工具的图像与视频结果)。
在对应提交运行 `python3 -IB docs/evidence/serve-program-input-20261220/verify.py` 复核[原始回执](change-validation.json)。

## 结果

程序调用 `read`，要求 JSON 的 `value` 为整数。请求完成并重开存储后，通过原回答或会话提交一条结果。
本轮工具声明不能改变原程序的约束。旧版在打开程序状态时直接使用拼接后的历史下标，
新版在校验失败后统一投影到本次输入。原本随本次提交的四个条目仍指向最后一个结果。

| 调用方式 | 错误 | 原字段 | 修正后 |
|---|---|---|---|
| 原回答与会话，各测生成及计数 | `invalid_tool_output` | `input[3].output` | `input[0].output` |
| 同上 | `invalid_program_state` | `input[3]` | `input[0]` |
| 本次提交完整历史 | `invalid_tool_output` | `input[3].output` | `input[3].output` |

拒绝后查回原响应或列出会话，逐字节对照未变。正确结果 21 仅产生一条程序输出 42。
[原生测试](../../../tests/server_responses_program_execution_test.cpp)还覆盖冻结队列、
重开压缩、流式终态、内联文件输出和只计数不执行。程序和对象存储使用真实工作进程，模型增量由夹具提供。

## 尚未通过的独立组合

[原始主机记录](host.json.gz)包含首次八项测试，六项通过。
另一个失败为[程序子调用的视频回填 #918](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/918)。
文本文件、WebM 和尾部文字经文件处理后，在工具子项的格式检查报 400。
原始用例保存在 `case918`，可插入 `responses_program_api_stored_resume_sse_and_final_answer` 之前重建。
本项修复仅重跑定位与已有程序行为共七项，全部通过。程序直接输出视频和程序读取客户端回填视频分别验收。

[修复前](first-link.json)和[修复后](units-link.json)的测试入口与摘要均校验。
[程序](native.json)与[上一版本](../serve-mcp-video-20261220/native.json)仅一份生产输入变化。
无 HTTP、GPU、外部账户或性能测试。交付源码，设备 rev794 不变。按基线重编即可回退。

## 图文结果的公开字段

[#919 评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/919#pullrequestreview-6425605696)
发现程序自身的 `program_output` 曾误用普通函数回填的字段映射。关闭媒体后显式重交图文程序，
生成准备报错到不存在的 `input[2].output[1]`。[补验记录](program-result/host.json.gz)保留原失败、
中间及前次测试源码，修复后生成和计数都指向 `input[2].result`，继承历史时指向 `previous_response_id`。
[复审版本](program-result/native.json)八项全过。此次增加的第八项是程序输出图像，#918 仍单独追踪。
