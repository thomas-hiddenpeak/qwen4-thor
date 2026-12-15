# 子代理结束后的主回答和结构化读取

2026-12-15。服务端写入与回放按 L2 验收，独立客户端按 L1 验收。**使用子代理并要求正确交接主回答的部署需更新原生程序。** 设备 rev788 的主备包仍含旧写入逻辑。普通单助手不经过该触发路径。

当最后一个工具名额用完，调度器会立即执行排队的子代理。子代理消息已发出结束事件。若主助手紧接着输出同类正文或同类拒答，旧写入器会修改已结束的子代理消息，导致 ID 混用、回放冲突和主回答缺失。新写入器从新消息开始，后续主回答片段仍合并到同一条。已损坏的存量记录没有可靠的自动拆分方法。保留原始 ID、游标和工具执行账本，遇到冲突停止依赖该结果的动作，不能自动重提可能产生副作用的请求。

## 应用接入与回退

传入原始请求和实际查询选择器。SDK 的 `output_text` 可能包含所有发言者的正文。对 `json_schema` 或 `json_object` 使用以下方法取主回答，数字拼写保持原样。

- Python 调用 `response_structured_text(resource, request=body)`。
- Node 调用 `responseStructuredText(resource, { request: body })`。
- 仅子代理回答或拒答都不能完成主助手的结构化请求。子代理拒答不能免除主助手的必选工具调用。合法的主助手拒答、等待客户端操作、预热和非成功终态没有最终 JSON 时返回 `None` 或 `null`。合同冲突报错。应用仍需自行处理大整数和业务规则。

独立包保留[引用、归属和托管调用检查](../serve-client-citation-order-20261215/README.md)，只替换 Responses 两种实现和类型声明。Chat 及其账本格式没有改动。使用包含本阶段修改的 Git 树生成归档，保留旧导入路径供回退。仅替换客户端无法修复设备写入。随包更新需在综合发行中分别验证主备程序与客户端。

~~~bash
set -eu
mkdir -p build
bundle=build/q4t-chat-responses-structured.tar.gz
git archive --format=tar --mtime=2000-01-01T00:00:00Z "$(git rev-parse 'HEAD^{tree}')" -- LICENSE \
  tools/examples/{chat_client.py,deadline_http.py,js/chat_client.mjs,js/node_transport.mjs} \
  tools/serve_responses/stream_client.{py,mjs,d.mts} | gzip -n > "$bundle"
printf '%s  %s\n' 2c8e23e943c04a67c3cee8eb73a7d062a5e5ffacc2a5fc14b21614c451fc09f7 "$bundle" | sha256sum -c -
target=$(mktemp -d build/q4t-client.XXXXXXXX)
tar --no-same-owner -xzf "$bundle" -C "$target"
printf '%s\n' "$target/tools/serve_responses"
~~~

## 针对性验收

- [Thor 记录](thor.json)比对两份已登记包的源摘要，复用主包 14 个库和[已验回放读取器](../serve-response-replay-content-20261215/README.md)。逐一核对 1,152 份输入，替换已合入的回放读取和本次写入实现。没有重建回退包。旧写入器在连续正文、连续拒答和截断三个真实调度测试中都没有新建消息。修复后 3 项通过，另有 [21 项组合回归](selected.list)通过。执行时用可控增量和子任务回调，覆盖入队、调度、续写、落盘、关闭后重开与回放，未运行模型。
- [输出器](writer.cpp)生成[原始对照](before.jsonl)和[修复记录](fixed.jsonl)，包含刻意构造的无主回答及格式错误。每版 9 份记录、6 种存储视图。[原版](before-replay.json)的 4 份混写记录在完整、含选择器、末帧及空后缀都返回 503，普通 GET 仍可读。[修复后](fixed-replay.json)均可回放。回放验证事件与终态一致，业务格式另由读取器核验。
- 在同一监测租约下，使用隔离对象库和本机 HTTP 夹具完成 [72 次实际 SDK 查询](fixed-http.json)，涵盖完整流、续读、旧记录拒绝及跨租户 404。每个 SDK 12 次，夹具关闭后已释放租约。
- [独立包](manifest.json)通过 Python 117 项、Node 111 项和 TypeScript 严格检查。六版 SDK 包括 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步，以及 Node 6.34.0、7.47.0。模拟传输覆盖完整流、同 ID 取回与后缀。上一版误拒 60 次、放过 90 次错误。新包在相同数据上得到 120 次正常读取和 150 次预期拒绝，核对了原样返回的 9007199254740993、工具选择、请求次数和游标。
- 复用[三份原生调度记录](records.json)补验 90 次读取。公开投影只为工具回执增加空 logprobs，并与终态逐字段比对。单独保留[全部读取结果](outcomes.json.gz)。私有存储不含该空字段，初版夹具将两者直接比较时在 SDK 启动前退出。修正夹具时未改变记录或客户端。

- 在上述 360 次读取之外，增加 160 次显式汇总正文的对照。初版 85b4db2ea 在 Python 的 8 个入口放过 64 次冲突，在 Node 的 2 个入口放过 4 次截断冲突。新客户端准确接受 80 次，拒绝 80 次。原 360 次的结果逐字节未变。类型声明与严格检查夹具未变，复用已通过的类型检查。
- Python 的计算属性会遮住服务发来的同名字段，读取器优先核对 SDK 保存在 model_extra 中的原字段。Node 的普通 JSON 查询直接覆盖原值。需要核对原始汇总字段时使用[原始查询回调](../../../tools/serve_responses/README.md#visible-answers-and-resumable-streams)，此处 160 次读取中的 Node 查询已按该方式验证。调用方已交给 SDK 转换并丢失的值无法事后核对。

在源码根目录执行 `python3 -IB docs/evidence/serve-structured-agent-answer-20261215/verify.py` 可离线核验。此阶段没有推理质量、语音合成、性能或设备登记结论。下一次 L3 在两包核对子代理耗尽工具预算后的续写、拒答、截断、结构化和恢复。用户负责的长稳和暂缓的 R07 冷启动保持原交接。
