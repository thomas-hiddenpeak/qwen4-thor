# 已存 Chat 的消息声明与分页

这是 [Chat 历史合同](../serve-chat-history-presence-20261216/README.md)的下游补验。原协议检查只读现成的应用声明来生成 OpenAPI。两者可以同时落后于消息源。应用构建器根据固定的 SDK 类型图独立生成后发现两处差异。

- `chat_input_message` 除了缺少同批 ID 约束，还保留了更早的规则，旧式函数调用旁的 `tool_calls` 只允许 null。现允许省略、null 或空数组。
- `stored_chat_message` 同样约束一批中的 ID。新增反例还证明原有声明能放行旧式函数调用和非空现代列表并存。现在两份消息定义共用同一条互斥规则。跨行结果配对只在提交完整请求时检查，允许读取以调用结尾或以结果开头的历史页。

协议生成器在发布请求声明后、内嵌 OpenAPI 前核对 35 个共享定义。只读检查会指出差异。写入前比对应用构建器的完整输出，发现无关更改或不同类型图就中止应用文件写入。原应用与内嵌副本逐项比较，仅上述两处改变，其余 4,863 个定义一致。没有引入服务依赖。

## L1 记录

- 复用[原生 TLS 回包](../serve-chat-mixed-history-20261212/http.json.gz)的两页六条消息。原记录和存储代码均与原 L2 证据的指纹一致。两页原文和仅含调用或仅含结果的构造页都通过独立声明与 OpenAPI 校验。
- [测试记录](checks.json.gz)保留应用生成器首次未传类型图的调用、传入后确认的差异、四处旧断言失败及一处双重调用格式反例。已存消息 5 项、跨入口历史 11 项、拒答与媒体文件 3 项通过。分级规则 28 项首次通过 27 项，补上原有回执测试所依赖的两项新增检查后单独复核余下一项通过。证据脚本首次直接比较了两种不同根路径的引用，现按内嵌 OpenAPI 的文档根核对。
- 主备包均保留 rev790。[读回](readback.json)记录旧应用和 OpenAPI 文件及新目标。下次综合发行与客户端一起核对，未重跑模型、部署或修改旧记录。

```sh
python3 -IB tools/serve_protocol/build_contract.py --check
python3 -IB tools/serve_responses/build_contract.py --types docs/evidence/serve-input-tokens-cpu-20261110/application-types.json --check
python3 -IB docs/evidence/serve-stored-chat-association-20261216/verify.py
```
