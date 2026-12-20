# 会话历史在两次读取之间有变化

[#1043](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1043) · A08、A12、Q01 · L1。
[源码助手](../../SDK_METHOD_COMPATIBILITY.md#会话历史分页与重取)接受按处理顺序保存的完整 ID 列表，
以末项作为 `after`。当原来的工具项重新挂入会话，已处理过的任何 ID 重现都会拒绝本页。
[摘要](helpers.json)列出当前与前一版助手。回退到 `2311af8d0` 后，应用需自行逐页核对。
服务器、设备 rev794 和独立读取器包均保持原状。

## 证据与边界

使用[工具发现业务](../serve-tool-discovery-business-20261113/business.tar.gz)中原始的
`business-02/conversation-items.request.json` 和 `conversation-items.wire`。
真实页为升序 6 项，包含工具发现、子工具、自定义调用及回填。其余用例从该页派生，
按两项切页并在内存中模拟会话变化与失败。应用提交进度前不能据此触发工具。
服务端在 `src/server/conversation_state.cpp` 的 `PageStoredItems` 查找游标。
空会话首次查询可以返回空页。传入 `after` 时，游标指向有效末项也可以返回空页。
找不到游标时返回 400，`param` 为 `after`。两种合法空页均由客户端单测覆盖。
无法由多次读取证明会话未变化，未见过的项也可能在读到前被移除。

| 观测 | 次数 | 结论 |
|---|---:|---|
| 原始页 | 18 | 完整对照六项公开内容、ID 与原始查询 |
| 首页、断开后重取、末批、追加、降序 | 90 | 按处理顺序选择游标。断开与手动重取使用相同参数 |
| 合法空页 | 18 | 成功，两个 ID 为空字符串，后续页标记为假 |
| 原游标已失效 | 18 | 保留 400、错误码和参数名，不回到首页 |
| 断连及 307、401、403、404、429、503 | 126 | 单次 GET，无跳转或重试。真实传输可能把跳转报告为连接错误 |
| 旧工具项重新出现、与新项混合 | 36 | 拒绝整页，进度保持不变 |

4 版 Python 同步、异步与 2 版 Node。密钥覆盖所有版本，工作负载身份覆盖 Python 2.8.1 以外版本。
模拟身份交换与传输，不访问真实账户、网关和 GPU。[恢复表](matrix.csv)保留
[先前 4,208 条](../serve-input-item-recovery-20261220/matrix.csv)并追加 306 条。
[索引](sdk.csv)仅会话项列表 GET 的六行变化。1,434 行中 840 行有关联记录，含 120 行仅单次发送。
Responses 504 条分页观测用共享读取逻辑重新回放，与原记录一致。

```bash
python3 -IB docs/evidence/serve-conversation-pages-20261220/verify.py
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --check
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --method GET --path '/conversations/{conversation_id}/items' --sdk python-3.55.1
python3 -IB tools/serve_audit/stored_write_matrix.py --method GET --path '/v1/conversations/{conversation_id}/items' --error-code invalid_request
```

按本提交复核。[验证器](verify.py)可附加 `--sdk` 和本机版本映射 JSON 路径，
键为表内 SDK 标识，值为 Python 解释器或 Node SDK 安装目录。
57 项客户端单测和 58 项矩阵与指南回归通过。首次 TypeScript 编译发现共享类型遗漏字段，
补回数组结尾及两个 ID 和续页标记后，新旧示例均通过两版编译。
[回执](change-validation.json)绑定原件、客户端、观测和审计材料。
