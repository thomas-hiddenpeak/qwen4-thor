# 历史分页中的工具媒体和消息图片

[#1147](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1147) · A01、A07、A08、A12 · L1。
使用[同版源码助手](helpers.json)读取 [Responses 输入项和会话列表](../../SDK_METHOD_COMPATIBILITY.md#历史分页中的媒体)。
Python 或 Node 各自只需一个实现文件。回退到 `0833ab30e` 时，在应用内按当次请求检查原始分段。

## 风险与结果

原助手会在 ID 和游标合法时交付损坏的工具媒体，甚至把未选择的消息图片原文带入业务历史。
新助手按 [C++ 写入](../../../src/server/responses_state.cpp)、
[字段投影](../../../src/server/conversation_state.cpp)与[文件和图片来源](../../../src/server/file_input.cpp)
核对直接分段。显式屏蔽只适用于消息的图片地址。工具返回的任意字符串保持原样。对旧存档中不合约的来源保留原页位置和业务回执，不能由缺省字段猜测被隐藏的内容。

[用例](cases.py)复用[实机文件、图片及六种错误写入](../serve-response-media-sources-20261218/README.md)
和[含工具视频文件的历史页](../serve-tool-video-20261220/README.md)。错误页在内存里构造，不能据此推断设备曾写入这些错误。
每个入口各有 81 个步骤，包括先提交一页、复用这一游标、坏页后再次显式读取合法页。
普通和 beta 输入项以及会话各走 18 种 SDK、同步或异步、密钥或模拟工作负载身份组合。用例中含多代理头。
每步只发一个业务 GET，重试次数为零，不跟随跳转。六版 SDK 在隔离目录分别加载基线和候选单文件。

| 回放 | 基线 | 修复后 |
|---|---|---|
| 可交付内容 | 1,080 次原样返回 | 1,080 次原样返回 |
| 损坏来源、错误屏蔽或非法容器 | 3,294 次误收 | 3,294 次整页拒绝 |
| 原输入项与会话回归 | [504](../serve-input-item-recovery-20261220/README.md) 和 [306](../serve-conversation-pages-20261220/README.md) 次已有记录 | 810 次结果和请求轨迹逐项相同 |

## 函数结果在两种历史中的空值

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1148#pullrequestreview-6434890311)发现首版 `927c12e47` 只考虑了会话直接写入的字段约束。
[原生输入图](../../../src/server/contracts/openai_item_types_v1.json)的函数结果可保留额外的空值。
[本机 CPU 探针](probe.cpp)通过[原生处理器](native.py)在新对象目录验证 5 个正例、14 个反例。
另向空会话写入一次含文件的函数结果，用固定的合成回答完成，分别读回 Responses 输入项和绑定会话。
[两份记录](native.json)都保留了文件地址和缓存标记的显式空值。图片省略 detail 可用，显式为空则拒绝。
[链接记录](native-link.json)的引擎和静态库与[既有实机候选](../serve-mcp-mixed-resume-20261221/after-link.json)一致，链接前核对了 1,157 个协议输入。未执行推理。

每入口新增 20 个步骤。原基线、首审版和修正版本各执行 4,374 次。首审版拒绝了 3,618 次，其中 324 次是误拒。
最终版修正全部 324 次误拒，仍拒绝其余 3,294 次。初版结果保留在 `initial`。

[原始对照](observed.json.gz)由[验证器](verify.py)离线核对。项目根目录执行
`python3 -IB docs/evidence/serve-history-media-pages-20261221/verify.py`。
在本提交重跑候选可追加 `--sdk 文件`，JSON 的键取脚本中的六个版本名，值为 Python 解释器或 Node 包目录。
补充 `--before 目录`、`--initial 目录` 可分别重跑基线和首审版。另通过 Python 77 项、Node 71 项写入助手单元测试，覆盖发送后改变选择条件。

不解析媒体内容、不访问地址或查权限，不检验任意业务 JSON 或所有公开字段，不用分页触发执行。
本批不增加写入重试或恢复表中的业务回执。未改动八文件独立包、服务、存储与设备 rev794，未启用模型或外部网络。
