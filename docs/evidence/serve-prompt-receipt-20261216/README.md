# 在 Responses 续读和返回工具调用前核对提示模板

2026-12-16，L1。Python 和 Node 独立客户端可以直接更新。[获取和核验](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。
[清单](readback.json)记录了 8 个文件，只有两个读取器和 TypeScript 声明与上一版不同。
新包 SHA-256 为 `76f964eef3dba241ed9baa81ad0d75d96db8fe82ab1bd7bb5d032a731902cb8e`。
设备仍登记 rev792，随包客户端保持原样。持久任务的 18 个运行文件均未变，无需迁移。

## 应用如何恢复

1. 向读取器和工具筛选函数传入发出时的完整请求。若应用必须指定模板版本，在创建时就传 `prompt.version`。
   允许服务选默认版本时，客户端从第一份已核实的完整快照取得版本。只有 ID 的进度通知不能确定版本。
2. 同一进程保留 `ResponseStreamCursor`。游标只为模板保存 ID 与变量的摘要和独立的版本号。
   跨进程时，在可信存储中保留原请求或其可恢复引用，同时记录 `response_id`、`sequence_number`、
   `saw_output` 和只读属性 `prompt_version`。不要将文件、密钥或原请求写入日志。
3. 恢复时在传给读取器的请求副本中填入已保存的版本，只查询已有响应。只有序号和一次 GET
   无法还原此前选中的默认版本。缺少可信版本且业务要求固定版本时，先核对原始快照，再交给工具层。
   对于模板不一致的回包，保留最后已核验的位置，不重发创建请求，不执行工具。

Python 示例假定应用保存了模板请求、已核实的版本和续读位置，`api` 仍使用原租户。

```python
from tools.serve_responses.stream_client import (
    ResponseStreamCursor, read_response_terminal, response_client_calls,
)

version = saved["prompt_version"]
if not version:
    raise ValueError("缺少已核实的模板版本")
expected = dict(original, prompt=dict(original["prompt"], version=version))
cursor = ResponseStreamCursor(saved["response_id"], saved["sequence_number"],
                              saw_output=saved["saw_output"])
with api.responses.retrieve(cursor.response_id, stream=True,
                            starting_after=cursor.sequence_number) as events:
    result = read_response_terminal(events, cursor=cursor, request=expected)
selected = response_client_calls(result, request=expected)
```

`selected` 只列出候选。应用仍须校验工具权限和执行记录。若不提供原请求，读取器只能检查可见快照之间的一致性。

## 证据和适用范围

- 在 Thor 的私有对象库注册 4 个模板，原生 CPU 的 Responses 与 Realtime 各比较 40 次引用。
  16 次有效，52 次格式错误，修正声明原先误收的 44 次。
  另有 12 次结构合法，须访问真实注册表。6 次变量或接口不匹配返回 400，6 次租户、版本或 ID 查不到返回 404。
  失败的 Realtime 更新保留原设置。注册和追加另见[模板对照](../serve-realtime-prompt-contract-20261216/README.md)。
- 取历史 `background-tool` 终态，分别替换 ID、版本、变量，去掉版本或整个引用。直读固定版本，
  SSE 和断流查询沿用首个快照。两种语言的旧包在 30 个异常案例中均返回了工具，新包全部拒绝。
  新包 6 个正常案例均选出 `read_project_record`，未执行实际工具。
- 使用[原始业务记录](../serve-prompts-business-20261110/README.md)中 3 组事件，核对 4 版 Python SDK 同步与异步、
  2 版 Node SDK。120 次同进程恢复、30 次重建游标。各自拒绝错误的查询和流式结尾后，
  从旧位置读回正确终态。进程内模拟共 150 次 POST 和 450 次 GET，关闭自动重试。未连接模型或外部服务。
- 145 项 Python、137 项 Node、8 项模板、17 项历史关联和 8 项历史存储检查通过。
  声明生成核对和 TypeScript 5.9.3 严格类型检查通过。保留此前模型回答错误和其他未覆盖组合。

在交付提交下运行 `python3 -IB docs/evidence/serve-prompt-receipt-20261216/verify.py` 可离线复核
[记录](records.json.gz)里的来源、反例、SDK 请求次序和单测回执。归档中的 `drivers` 含跨进程重建用例。
