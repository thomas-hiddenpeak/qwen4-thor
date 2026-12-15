# Responses 托管函数与客户端调用

2026-12-15 · A07、A08、A11、A12、Q01、Q02 · L1。Python 和 Node 的读取器保留原始响应，单独提供函数与自定义工具的客户端筛选入口。可以独立更新应用。rev788 中的随包客户端和服务器仍待综合发行。

## 应用用法

给读取器传入原请求。读取保存结果时同时传入实际的 GET 字段选择。应用按返回的调用 ID 和业务账本确认是否已执行。查询、续读、重复交付都可能返回同一调用。若先前执行结果未知，应先查明外部结果。

~~~python
from stream_client import read_response_terminal, response_client_calls

result = read_response_terminal(events, request=original_request)
calls = response_client_calls(result, request=original_request)
~~~

~~~js
import { readResponseTerminal, responseClientCalls } from './stream_client.mjs';

const result = await readResponseTerminal(events, { request: originalRequest });
const calls = responseClientCalls(result, { request: originalRequest });
~~~

- 仅从通过校验的 completed 结果中筛选 function_call 和 custom_tool_call。客户端同名函数仍可选出。未完成或取消的响应不返回可用调用。Shell、补丁、MCP 审批和其他动作保留各自的处理流程。
- 服务托管的子代理关闭、恢复、技能文件读取和自动化管理会在同一个检查点发布函数与相邻回执。读取器同时检查保留 ID、名称、调用 ID、状态、归属及内容。托管工作计入共享工具预算。已由服务处理的调用不能代替必需的客户端函数或结构化答案。
- 发生记录冲突时停止派发，保留最后核验位置。中断后的结果查询不会凭空推进事件序号。本接口保留调用者提供的 SDK 对象。若应用继续直接遍历原始 output，仍须自行区分已处理的操作。

## 独立交付与回退

从包含本次改动的 Git 树生成独立包。保留原来的应用目录，先核对摘要再切换导入路径。无需修改设备服务、恢复配置或持久任务目录。持久任务继续遵守[运行版本和账本迁移要求](../../../tools/project_tasks/README.md)。

~~~bash
set -eu
mkdir -p build
bundle=build/q4t-chat-responses-managed.tar.gz
git archive --format=tar --mtime=2000-01-01T00:00:00Z "$(git rev-parse 'HEAD^{tree}')" -- LICENSE \
  tools/examples/{chat_client.py,deadline_http.py,js/chat_client.mjs,js/node_transport.mjs} \
  tools/serve_responses/stream_client.{py,mjs,d.mts} | gzip -n > "$bundle"
printf '%s  %s\n' 1da767a7f2b3969399100e68e971ef5c8832ab2a5aa1062587ad490c5bc19cd5 "$bundle" | sha256sum -c -
target=$(mktemp -d build/q4t-client.XXXXXXXX)
tar --no-same-owner -xzf "$bundle" -C "$target"
printf '%s\n' "$target/tools/serve_responses"
~~~

## 验证范围

[写入器](writer.cpp)在 Thor 使用已核对身份的原生输出库，生成 10 份合成的托管操作响应。每种操作分别跟随一条文本或一个同名客户端函数，未执行真实的子代理、技能或自动化变更。每个 SDK 入口另检中断后正常取回、回执错配和损坏前缀，合计 25 例。使用 Python 2.8.1、2.33.0、3.42.1、3.55.1 各自的同步和异步入口，以及 Node 6.34.0、7.47.0。SDK 使用进程内模拟传输，没有监听端口和模型启动。

| 观察 | 结果 |
|---|---|
| 前一独立客户端 | 150 个正常组合都被误拒，100 个异常也被拒。保留原始结果 |
| 新源码 | 100 个完整流和 50 个中断查询成功。50 个混合场景仅选出同名客户端调用。50 个错配和 50 个损坏前缀均被拒绝，游标停在首个托管项之前 |
| 解压后的联合包 | 以五份既有业务回包核验 50 次，包含命名空间函数、自定义工具、截断以及主备的程序续答。两端均未从截断结果选出调用。最初 Python 驱动只对 completed 结果检查筛选，补核 8 个截断组合后合并计数 |
| 单元与声明 | Python 109 项、Node 104 项通过。TypeScript 5.9.3 严格类型检查通过。独立包的许可及四份 Chat 文件与上一版逐字节一致 |

运行 `python3 -IB docs/evidence/serve-managed-stream-pairs-20261215/verify.py` 可离线核对[输入](records.jsonl.gz)、[逐项结果](outcomes.json.gz)及[归档身份](manifest.json)。首次生成器编译缺少 OutputJson 声明，补入已有输出头文件后零警告构建。托管回放的[原生入口验证](../serve-response-replay-builtins-20261215/README.md)另列。
