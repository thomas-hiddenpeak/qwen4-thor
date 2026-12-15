# Responses 终态一致性和截断回放

2026-12-15。原生提交、恢复及回放按 L2，独立客户端按 L1。基线为 03009bf76。设备仍为 rev788。使用上一版已登记主包的 14 份链接库。比对主备包源清单，主包 1,152 份输入中的差异仅涉及已合入的回放、输出和本次状态处理。没有启动模型、替换设备程序或访问在线供应商。

## 业务约定

完成或耗尽预算时，正文和推理都应结束。子代理可先耗尽预算，主助手仍可正常回答。主回答或推理仍未结束时，不能将整轮标为成功。失败与取消允许保留未结束的诊断片段。

- 写入前核对状态。原始状态冲突时，查询、续读、恢复和使用 previous_response_id 续聊均报 503 response_state_invalid。其他租户仍得到 404，所属租户仍能删除损坏的记录。只损坏事件、资源本身完好时，普通 GET 可用于查看原始资源，回放不会交付冲突内容。
- 读取器核对开始、结束和终态中的消息状态，也检查截断前收到的正文、归属、摘要结束标志和概率片段。带时间戳的原生流在预算耗尽时仍需闭合文本。旧投影可以在段内中断，只核对已收区间。断流取回和后缀读取都不能证明未收到的片段。
- 只有通过核验的成功终态可以提供待调用工具。收到冲突时保留最后可信游标，核对原请求和工具执行账本。不要把未核验的文字交给下游动作，也不要自动重提可能产生副作用的请求。

## 校验范围

1. [Thor 记录](thor.json)保留了旧版提交错误状态、重启后仍能取回冲突记录两处失败。新实现通过相同两项和 [32 项组合回归](selected.list)，覆盖 WebSocket、会话、取消、子代理、恢复和摘要。
2. [样本](scenarios.py)复用[上一阶段的真实写入路径](../serve-structured-agent-answer-20261215/README.md)，并由[原生输出器](summary.cpp)生成两份推理摘要。6 份正常对照、7 份资源状态冲突和 9 份事件冲突均经独立对象库关闭重开。每份核对 6 种读取，合计 [132 次原版](before.json)和 [132 次修复后](after.json)。6 份正常和 9 份事件冲突的返回码、游标和回放正文摘要保持一致。旧版 7 份错误快照都允许普通 GET，其中 6 份还允许流式读取。新版 7 份均拦截。冲突由副本注入，不代表线上已发生。
3. 同一监控租约下，六版 SDK 通过本机回环实际完成 [90 次 HTTP 读取](fixed-http.json)，每版 15 次。检查正常流、末帧、冲突拒绝和跨租户隔离。按完成回执核对了夹具终止与租约释放。
4. [独立包](manifest.json)通过 Python 121 项、Node 115 项。TypeScript 声明和使用示例哈希未变，复用上一版严格检查。四版 Python 的同步与异步加两版 Node 共 10 个入口。每项用完整流、后缀和同 ID 查询三种方式核对。660 次状态对照中，旧版放过 390 次冲突，包括 30 次在消息仍标为进行中时提供客户端调用。新版接受 180 次合法读取，拦下 480 次冲突。
5. 复用[真实概率记录](../serve-responses-business-20261109/business-01/probabilities-replay.wire)，派生预算耗尽和修改 token 分数、候选及字节的副本。另有 180 次模拟读取，旧版放过全部 120 次异常，新版接受 60 次正常对照、拦下 120 次异常。[原始观察](outcomes.json.gz)包括 SDK 入口、请求次数、结果、调用及游标。这些是回放，不包含新采样或生成质量结论。

## 取包与回退

在含本次修改的仓库根目录，用 Bash 提取。Chat 及其持久任务身份未改。保留旧导入路径，可切回[前一版客户端](../serve-structured-agent-answer-20261215/README.md)。客户端能阻止交付冲突响应，无法替代服务端的持久化和续聊保护。依赖后者的部署需在下次综合发行验证主备包。
~~~bash
set -eu
mkdir -p build
bundle=build/q4t-chat-responses-terminal.tar.gz
git archive --format=tar --mtime=2000-01-01T00:00:00Z "$(git rev-parse 'HEAD^{tree}')" -- LICENSE \
  tools/examples/{chat_client.py,deadline_http.py,js/chat_client.mjs,js/node_transport.mjs} \
  tools/serve_responses/stream_client.{py,mjs,d.mts} | gzip -n > "$bundle"
printf '%s  %s\n' d8a4e8923f8a86268bdb9c3b85d5084bf60d79fbdb588885232d1032c71d6dfa "$bundle" | sha256sum -c -
target=$(mktemp -d build/q4t-client.XXXXXXXX)
tar --no-same-owner -xzf "$bundle" -C "$target"
printf '%s\n' "$target/tools/serve_responses"
~~~

执行 `python3 -IB docs/evidence/serve-message-terminal-20261215/verify.py` 可离线复核。R07 冷启动仍暂缓，长稳由用户执行。
