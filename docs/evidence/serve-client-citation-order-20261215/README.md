# Responses 客户端的交错引用与消息归属

2026-12-15，L1。独立包沿用[上一版的客户端调用筛选](../serve-managed-stream-pairs-20261215/README.md)，只更新 Python 和 Node 的 Responses 读取器。Chat 与 TypeScript 声明未改。当前设备 rev788 的服务和客户端仍沿用原包。

## 使用与回退

从包含本次修改的 Git 树生成联合包，核验后将应用导入路径切换到解包目录。保留原应用目录，需要回退时恢复原导入路径。持久任务仍须遵守[版本与账本迁移规则](../../../tools/project_tasks/README.md)。

~~~bash
set -eu
mkdir -p build
bundle=build/q4t-chat-responses-citations.tar.gz
git archive --format=tar --mtime=2000-01-01T00:00:00Z "$(git rev-parse 'HEAD^{tree}')" -- LICENSE \
  tools/examples/{chat_client.py,deadline_http.py,js/chat_client.mjs,js/node_transport.mjs} \
  tools/serve_responses/stream_client.{py,mjs,d.mts} | gzip -n > "$bundle"
printf '%s  %s\n' b7c319e923101fb3c4a3713fe7acf8e70d5626d41e110192a70518c9c6ba0eb6 "$bundle" | sha256sum -c -
target=$(mktemp -d build/q4t-client.XXXXXXXX)
tar --no-same-owner -xzf "$bundle" -C "$target"
printf '%s\n' "$target/tools/serve_responses"
~~~

读取时传入原始流请求。正文片段可夹有多条引用，每条都必须符合终态内容、编号和当时已出现的字符位置。若从游标开始且通过普通 GET 补全，缺失两端时只能证明所见区间与终态相容，无法确定重复文字的唯一来源。结果冲突时保持游标，不执行依赖该结果的动作。主助手与子代理的发言分别核对消息 ID 及 agent_name。

## 针对性核验

- [221 项单元回归](manifest.json)全部通过。Python 113 项，Node 108 项。覆盖跨表情字符的引用、重复编号、变更来源、游标位置、查询与发言者错配。
- 复用[原生文件引用记录与中文边界对照](../serve-response-replay-content-20261215/README.md)，组合出 16 个引用样本。[原生输出器](writer.cpp)用既有库生成正文、拒答和主助手连续事件，派生 11 个归属样本。没有执行子代理任务。
- 六版 SDK 使用模拟传输。Python 2.8.1、2.33.0、3.42.1、3.55.1 各自覆盖同步、异步，Node 6.34.0、7.47.0 各一个入口。旧版共误拒 50 次合法交错，另放过 70 次发言者冲突。解包后 10 个入口各核对 27 个样本，[120 次正常读取和 150 次冲突拒绝](outcomes.json.gz)符合预期，同时检查同 ID 查询次数和游标。无外部请求、模型启动或设备登记。

可在仓库根目录运行 `python3 -IB docs/evidence/serve-client-citation-order-20261215/verify.py` 离线复核。下次综合发行仍需查验随包文件和应用回放。
