# 从旧函数声明切换到现代回包

旧式 `function_call` 只能表达一次调用。使用 [Python](../../../tools/examples/legacy_tools.py) 或 [Node](../../../tools/examples/js/legacy_tools.mjs) 源码入口，将下一次请求显式转换成 `tools` 格式，可以保留以前的助手和函数消息。对 rev782，这也是使用严格参数的现有入口。转换函数只构造请求，不发送、不重试、不执行工具。它不会改动已登记程序或原请求。

```python
from tools.examples.legacy_tools import migrate_legacy_functions
from tools.examples.chat_client import prepare_tool_calls, append_tool_results

body = migrate_legacy_functions(dict(previous, parallel_tool_calls=True))
reply = client.complete(body)
if reply.finish_reason == "tool_calls":
    plan = prepare_tool_calls(reply, validators)
    results = {call.call_id: read_record(call.arguments) for call in plan}
    history = append_tool_results(body["messages"], reply, results)
```

```js
import { migrateLegacyFunctions } from './tools/examples/js/legacy_tools.mjs';
import { prepareToolCalls, appendToolResults } from './tools/examples/js/chat_client.mjs';

const body = migrateLegacyFunctions({...previous, parallel_tool_calls:true});
const reply = await client.chat(body);
if (reply.finish_reason === 'tool_calls') {
  const plan = prepareToolCalls(reply, validators);
  const results = Object.fromEntries(plan.map(c => [c.call_id, readRecord(c.arguments)]));
  const history = appendToolResults(body.messages, reply, results);
}
```

示例假定本轮已添加用户消息，且只注册一个经过授权的同步只读函数。应用应当在执行前验证所有调用的名称、参数、数量与权限。只使用当前请求允许的注册表。旧历史中的参数文本按原样保留，即使它记录的是上轮被拒的非法参数。实际回填取本轮所有调用的 ID。

- 缺省并行选项保留每轮一次。只有显式传入 `true` 才开放并行。自动、禁用或指定函数选择均保留。声明含有多个同名函数、选择不存在的函数、混用非空新旧控制或给并行开关传空值时，转换直接报错。
- 入口只转换声明与选择，完整 schema 和历史仍由服务校验。若还要限定允许调用的工具集合，请在发出请求前设置现代 `tool_choice`，见[两份实际请求](replay.py)。直接向服务发送旧式声明并要求并行仍报字段冲突。这里没有将其计为原生通过。
- Python 和 Node 各四项检查，使用[同一批 24 个反例](../../../tests/fixtures/legacy_functions.json)。两者对五种转换生成相同请求，当前 CPU 规划器与[原始五组现代计划](../serve-chat-tool-presence-20261214/observed.json.gz)完全一致。
- 四版 Python SDK 以严格模式、两版 Node SDK 通过内存传输重放[实机原件](../serve-legacy-strict-20261214/http.json.gz)，核对提交的请求、两条调用的 ID、结果归属和最终答案。3.x Python 首次回放因导入旧版 HTTP 库失败，改用这两版 SDK 自带环境中的 httpx2 后通过。这里没有新发网络请求，也没有把客户端转换算成新的实机生成。

## 持久项目查询的单调用限制

[项目任务执行器](../../../tools/project_tasks/README.md)每轮只发起现代串行读取。旧执行器只检查总预算和参数，两个合法调用在一次回包内仍能执行。[修复前](before-tasks.json)执行两次读取，[修复后](after-tasks.json)在任何读取前记录 `FAILED` 和 `response_or_business_contract`。工具已禁用或者回包改用无 ID 的旧方言时，同样停止派发。

[正常旧任务](upgrade.json)仍按精确源码身份显式迁移，四种状态保持原意。未改写旧任务和已有记录。用原执行器创建的六份超额批次在 [Thor 本机复核](recovered.json)，使用真实任务文件和文档，模型回包来自测试客户端。

| 旧任务现场 | 新版接管后的结果 |
|---|---|
| 已保存响应、已保存计划、已保存第一次读取结果 | 显式恢复后失败，未执行剩余读取 |
| 已记录开始或已返回但结果尚未保存 | 保持 TOOL_UNKNOWN，拒绝 repeat-read，允许 abandon |
| 已经完成 | 保持原终态和历史，未重新执行 |

14 份原始预检或生成记录保持不变。24 项任务测试与 4 项迁移回归通过。该部分按 L2 实机验证，客户端转换按 L1。可在仓库根目录运行 `python3 -IB docs/evidence/serve-legacy-migration-20261214/verify.py` 离线复核。用 [历史写入与接管脚本](recover.py) 可重建私有临时任务。见[验收清单](change-validation.json)。
