# Chat 用量明细和工具恢复

2026-12-15，A01、A12、Q01、Q02。Chat JSON 和 SSE 读取器按 L1 验收。Python 读取器同时属于持久任务的源码身份，单独按 L2 在 Thor 私有目录验收升级。没有启动模型、请求在线服务、修改现有任务库或变更 rev788。

## 应用如何更新

仅使用 Chat 或 Responses 的应用可采用同一份独立归档。已核对许可证、Python 和 Node 两个 Chat 读取器及相应传输模块、Responses 读取器与 TypeScript 声明。保留应用原来的目录用于回退。不要覆盖服务包或将独立模块直接写入持久任务的运行目录。

在包含本次改动的仓库根目录，用 Bash 执行下列命令。摘要核对失败时停止切换。

~~~sh
set -eu
mkdir -p build
bundle=build/q4t-chat-responses.tar.gz
git archive --format=tar --mtime=2000-01-01T00:00:00Z "$(git rev-parse 'HEAD^{tree}')" -- LICENSE \
  tools/examples/{chat_client.py,deadline_http.py,js/chat_client.mjs,js/node_transport.mjs} \
  tools/serve_responses/stream_client.{py,mjs,d.mts} | gzip -n > "$bundle"
printf '%s  %s\n' 6191ddec9634bedb4781662bbb8f2df0130dde53ac1148831338dbce6ab6c139 "$bundle" | sha256sum -c -
target=$(mktemp -d build/q4t-client.XXXXXXXX)
tar --no-same-owner -xzf "$bundle" -C "$target"
printf '%s\n' "$target"
~~~

从新目录导入 [Chat 客户端](../../AGENT_TOOL_CLIENT_2026-11-02.md)或 [Responses 读取器](../serve-responses-lifecycle-20261215/README.md)。[设备记录](thor.json)保留逐文件摘要。对照 rev788 主备登记清单和实际文件，旧版 Chat 的四个模块与改动前一致。解压后的 Chat 读取结果与源码一致，Responses 三个文件与已验独立归档逐字节相同。Node 应用继续使用自身的 SDK。

持久项目任务请按[迁移流程](../../../tools/project_tasks/README.md)使用完整源码和原账本快照。旧写入端为主线 `80a1ea9e6`，明确登记其 18 个源码文件。升级前先核对任务状态、请求和工具预算。结果未知时保持原有人工处理边界，禁止通过重试来恢复状态。

## 验证与限制

[固定参考声明的字段投影](counts.json)与项目声明都要求两个明细字段在出现时为对象。解析省略、合法空对象和零计数，拒绝显式 null、布尔计数、越界数值和会舍入到整数的分数。对输入文本、图像、缓存写入和输出文本分别检查不超过所属总量。缓存和模态可以重叠，未强求相加等于总量。跨语言计数范围为 0 至 2⁵³−1，工具参数仍单独保留精度。

使用[六份历史原始回包](../serve-chat-usage-contract-20261211/managed.http.json.gz)，覆盖工具、音频输入和带思考预算的 SSE。只在副本的用量字段上构造对照。每个读取器 56 项，原始和合法投影共 18 项，反例 38 项。[逐项结果](results.json.gz)包含调用终态和用量。新旧读取器均保留合法输入。旧 Python 放行 34 个反例，旧 Node 放行 26 个，新版均为 0。它们是故障注入，不能据此估计线上发生率。

工具日志测试另将两条历史请求的自动 ID 映射为调用方持有的 ID，保留原工具参数，构造原始报文与已存回执同时携带相同错误的场景。20 份隔离日志中有 6 份合法记录和 14 份反例。旧版将 12 份反例列为待执行，新版全部判为记录无效，未暴露待执行调用。每次检查前后比较文件内容，不发出请求。

[任务升级](upgrade.json)从旧源码写出四种状态，核对快照、预算和已有结果。未知状态不重试，已知结果的显式续答只使用一次模拟模型调用，无重复工具读取。来源摘要被改动后拒绝迁移。测试使用私有 SQLite 与本地传输替身。

直接回归共 413 次，含 Python 99、Node 两版各 108、桥接 16、回执 23、工具恢复 41、迁移 18。执行 `python3 -IB docs/evidence/serve-chat-detail-20261215/verify.py` 可核对原证据并复验当前客户端和任务迁移。下次综合发行只需按实际改动复核两包文件与适用的客户端组合。
