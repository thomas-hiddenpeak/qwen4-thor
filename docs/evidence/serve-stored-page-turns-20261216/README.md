# 已存 Chat 的工具回填与跨页续聊

仓库内的 [Python SDK 助手](../../../tools/serve_chat_storage/python_client.py)现在区分单页展示与完整续聊。使用同一版源码和校验声明，不需升级独立客户端、主备包或设备 rev792。

## 接入方式

- `list_stored_messages` 保留返回顺序和全部原字段。先核对位置，再按时间顺序检查调用和结果。正序或倒序页都允许在并行回填中间切开。仅当分页位置确实允许时，调用才能留待后页，结果才能来自前页。可见结果的混用或重复、同页外来 ID、旧式函数名不符、被打断的批次、余下位置不足均会失败。原生无 ID 路径和不同批次复用 ID 仍然有效。
- `restore_stored_history` 用现有 SDK 按升序读页，再调用[完整历史读取器](../../../tools/examples/chat_client.py)检查跨页调用、历史顺序和全局媒体上限。沿用最多 4,096 条输入和 32 MiB 重编码页总预算。仅交付通过全部检查的可续聊输入，去除页字段，不附加已生成的回答，也不执行工具。
- 建议提供创建时的输入总数 `expected_count`。未知时无法单凭游标识别被截掉的完整末尾。消息 ID 绑定位置，不能认证同时修改且自洽的内容。分页读取失败时不要使用不完整的历史，不要重发生成。HTTP 例外仍由 SDK 提供，读取失败可能抛出 `ValueError` 或 `jsonschema.ValidationError`。

~~~python
from tools.serve_chat_storage.python_client import restore_stored_history, stored_messages_validator

history = restore_stored_history(client, completion_id, validator=stored_messages_validator(),
                                 expected_count=original_input_count, page_size=20)
~~~

## L1 结果

[原始记录](observations.json.gz)保存四版 OpenAI Python SDK（2.8.1、2.33.0、3.42.1、3.55.1）的本地模拟 GET。使用[原生混合历史](../serve-chat-mixed-history-20261212/http.json.gz)及[受控变体](turns.py)。首次复现中，原生第二页的工具结果 ID 被改写，原助手仍接受它。

| 范围 | 覆盖 | 结果 |
|---|---|---|
| 单页 | 前后两版分别做 32 种场景 × 正反两个方向 × 四版 SDK | 前版 256 次均通过。现保留 96 个合法页面，拒绝全部 160 个异常页面 |
| 整段历史 | 19 种历史 × 每页 1、2、6 条 × 四版 SDK，408 次模拟 GET | 保留 60 条，拒绝 168 条。其中 32 条需合并多个页面后才能拒绝 |
| 既有分页 | [切页与总数](../serve-stored-page-identity-20261216/README.md)、[响应与引文](../serve-stored-page-http-20261216/README.md) | 236 次判断及 SDK 异常类型保持不变 |
| 定向测试 | 存储 16 项、历史关联 22 项、展示投影 13 项 | 51 项通过 |

[SDK 驱动](pages.py)使用指定版本解释器，第一参数是校验环境的 site-packages 路径。增加第二参数 `all` 读取整段历史。设备未发出在线请求，未启动模型。首次尝试从系统解释器直接重放时缺少 `referencing`。完整协议重放使用项目既有的[固定校验依赖](../../../tools/serve_protocol/requirements-schema.txt)，[输出](replay.json)与四版本逐项比对。下列第二条命令独立核验分页边界、请求顺序、已知全历史输入和证据。

~~~bash
"$Q4T_SCHEMA_PYTHON" -IB docs/evidence/serve-stored-page-turns-20261216/replay.py
python3 -IB docs/evidence/serve-stored-page-turns-20261216/verify.py
~~~
