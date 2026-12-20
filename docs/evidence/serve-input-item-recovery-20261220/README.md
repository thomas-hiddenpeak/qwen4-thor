# Responses 输入项如何从最后一页继续

[#1041](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1041) · A08、A12、Q01 · L1。
普通和 beta 路径先前都有[真实项目发行查询](../serve-responses-sdk-business-20261128/requests.json)。
旧恢复表只有 beta 分页的独立观测。第二页丢失时，调用方需要保留原查询条件并决定何时重取。

使用[源码助手](../../SDK_METHOD_COMPATIBILITY.md#responses-输入项分页与重取)及[对应摘要](helpers.json)。
独立 Chat 与 Responses 包、rev794 主备包和服务器均未改变。退回 `e0293dd09` 后，按原身份、响应 ID、
已提交游标和选择器人工查回一页，核对内容与已处理 ID，禁止重放历史工具。

## 复核方法

`cases.py` 从原记录分别取普通与 beta 的响应 ID、两页消息 ID、角色、文本、续页标记和实际翻页条件，
重建列表。排序反转、字段投影、多代理头及错误均为内存夹具，未重放设备、网关或真实身份交换。
`probe.py` 和 `probe.mjs` 在真实 SDK 中调用通用 GET，捕获路径、参数、头、尝试次数和结果。
不使用自动分页器。模拟工作负载身份时只核对业务请求的重发行为。

| 覆盖 | 结果 |
|---|---|
| Python 2.8.1、2.33.0、3.42.1、3.55.1 同步与异步，Node 6.34.0、7.47.0 | 2.8.1 只用密钥，其余版本另测工作负载身份。共 18 个组合，各测两条路径、每条 14 项 |
| 首页、第二页丢失后显式重取、多代理、降序首页 | 成功 144 次。先保存首页游标，断线与重取的第二页参数相同 |
| 丢失回复，307、400、401、403、404、429、503 | 每项 36 次。每次调用只发送一次，未跟随跳转。真实传输也可能将跳转报告为连接失败 |
| 尾游标不符、重复上一页 | 72 次 HTTP 200 均拒绝。助手只验证当前页结构和游标，不证明跨页完整性或工具语义 |

[恢复表](matrix.csv)完整保留[前 3,704 条](../serve-sdk-beta-recovery-20261219/matrix.csv)，
新增 504 条 `offline_variant`。[兼容索引](sdk.csv)共 1,434 行，仅两个输入项路径的 12 行变化。
834 行有关联记录，含单次发送的 120 行。七个 beta 方法合计 612 条观测。
没有将新记录计作原生实机或真实账户验证。

```bash
python3 -IB docs/evidence/serve-input-item-recovery-20261220/verify.py
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --check
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --method GET --path '/responses/{response_id}/input_items?beta=true' --sdk node-7.47.0
python3 -IB tools/serve_audit/stored_write_matrix.py --method GET --path '/v1/responses/{response_id}/input_items' --operation page_async
```

以上按本次提交复核。给 `verify.py` 加 `--sdk` 和本机 JSON 路径可在无网传输中重新采集。
键为表中的 SDK 标识，值为对应的 Python 解释器或 Node SDK 安装目录。
[回执](change-validation.json)绑定原记录、观测、源码、测试和两张表。
验证覆盖 51 项写入助手测试、两版 TypeScript 声明检查和 56 项矩阵与操作指南回归。
删去结果、重复发送、串用普通和 beta、丢失选择器或头、错序、错游标或误报错误均由反例检查。
