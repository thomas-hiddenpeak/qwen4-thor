# Chat 与预检对空输出格式的处理

在旧 OpenAPI 声明中，`response_format: null` 会触发要求 `messages` 和解析输出的规则。JSON Schema 对非对象不执行 `properties` 和 `required`，因此原来的条件误匹配了空值。原始 `prompt` 或 `parse_response: false` 会被客户端的结构校验拒绝，原生规划器对同一输入则正常接受。新版仅对对象类型检查 JSON 格式条件。显式传空与省略此字段一致。需要 JSON、严格或强制工具时仍要求相应的消息和解析配置。

## 适用部署

这是声明变更，服务程序和参数默认值保持原状。rev780 两份包中 `engine/declarations/schemas/openapi.json` 都能复现问题。部署方可在新版声明可用前省略这个空值。生成客户端时可使用[独立 OpenAPI 文件](../../serve-openapi-bundle-v1.json)，其余预检身份要求仍按[既有核对结果](../serve-preflight-plans-20261214/README.md)处理。

## L1 证据

- 从 12 份请求生成 Chat 和预检各 12 项原生差分，覆盖原始提示、普通消息、工具定义、工具调用和结果历史、文本、严格及强制工具、JSON 对象、JSON Schema、空对象和类型为空的反例。初次有 10 项仅在声明层被误拒。以同一探针和 `--only-failed` 补验，10 项通过，其余 14 项原生结果复用。
- [媒体探针](media.cpp)另对 5 组内容执行 20 次原生规划，输入为图片、视频帧、PDF、音频和 PDF 加音频。每组包括省略、显式空值、文本格式和冲突的 JSON 格式。第一次未启用 ASR 配置，6 条音频请求因后端未配置而拒绝。保留该记录并仅在规划配置启用 ASR 后复核 8 条音频组合。这里只验证进入准备阶段前的规划，无转写、解码、HTTP 或模型启动。
- 前述 32 份不同的正文分别经 OpenAPI 的 Chat 和预检入口校验。旧源码及两份包的声明各误拒 20 个组合。更新后的 64 个组合全部符合预期，包含 22 个应当拒绝的反例。另有 4 项组合及文件合同通过，已通过生成物一致性检查。生成时一并同步上轮两份客户端文件的来源摘要。
- [原生记录](native.json.gz) · [修复前与两份包](before.json.gz) · [修复后](after.json.gz) · [用例清单](cases.txt)。仓库根目录可运行 `python3 -IB docs/evidence/serve-chat-history-shapes-20261214/verify.py`。使用 [schema 检查环境](../../../tools/serve_protocol/requirements-schema.txt) 的 Python 加 `--validate` 可直接校验全部 64 个入口组合。
