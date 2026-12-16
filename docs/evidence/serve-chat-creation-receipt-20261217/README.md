# 没有拿到 Chat ID 时按键找回原回答

2026-12-17 的 L2 验收覆盖同一租户的 `POST /v1/chat/completions`、原生 TLS 和存储进程。设备仍登记停用的 rev792，未切换主备包。该版没有此能力，应用须先核对实际入口和 `GET /v1/capabilities` 下的 `application_state.stored_chat_creation_receipt`。代理须转交 `Idempotency-Key` 和 `X-Stainless-Retry-Count`。

## 应用如何恢复

1. 每次业务操作生成独立随机键，使用 1 至 255 个可见 ASCII 字符，排除逗号。与 Responses、会话和已存元数据操作共用同一租户的键空间。首发前安全保存键和完整请求，设置 `store=true`，关闭 SDK 自动重试。使用 `Idempotency-Key` 发送一次。
2. 响应丢失后只查询。下面的 `original` 是完整的首发参数，`key` 是该次操作的原键。保留消息、工具、流选项、显式 ID 和取消令牌等原值。示例中的 `original` 使用 SDK 的标准参数。Python 如果另有 q4t 扩展字段，请将它们原样放入 `extra_body`。
3. 核对返回的 ID、原请求约束和已收片段。SSE 从头重建，不直接拼接旧片段。工具执行前按业务操作和工具调用 ID 核对本地执行记录。查询不会替应用撤回已执行的外部操作。

```python
answer = client.with_options(max_retries=0).chat.completions.create(
    **original,
    extra_headers={"Idempotency-Key": key},
    extra_body={"q4t_replay_only": True},
)
```

```js
const answer = await client.chat.completions.create(
  {...original, q4t_replay_only: true},
  {headers: {"Idempotency-Key": key}, maxRetries: 0},
)
```

| 遇到的情况 | 服务行为和操作建议 |
|---|---|
| 同一请求已提交 | 返回同一 ID 和原用量。JSON 反映当前元数据。流重建最终消息、工具与终态，分片、时序和填充可变。 |
| 仅查询时缺少回执，或已占用键而尚无可读答案 | `409 stored_write_outcome_unknown`，保留未知。生成中、保存失败、答案删除或原 ID 被复用都不能据此再次执行。 |
| 键已用于其他有效请求或目标 | `409 idempotency_key_conflict`，核对本地操作记录。 |
| 标记重试却未带键 | `409 stored_chat_outcome_unknown`，如已有原 ID，可单独 GET。 |
| 键缺失却要求仅查询、禁用存储却带键、查询标记为假 | HTTP 400，检查调用方参数。 |

原生入口在准备文件、搜索或调用模型前先占用一个私有对象，最长保留 24 小时。只有完整答案发布后，私有操作标识匹配才可读回。占用后发生错误也会消耗这个键。首次响应若已断流，部分内容可能未保存。过期清理后普通 POST 可能新建回答，恢复时始终显式加 `q4t_replay_only=true`。不得依赖跨租户、跨存储目录或代理丢头时的去重。

## 可复核的结果

- [实机记录](observation.json.gz)与[租约](lease.json)覆盖一次模型启动，47.58 秒内完成 29 条 TLS 业务请求。四次生成合计 662 个输入 token、28 个输出 token。重试、找回和拒绝路径均未增加计数。模型、入口、临时凭据和隔离域均已清理。48 次 NVML 采样成功，轮询不能排除采样间的短暂活动。
- Python 3.55.1 的 JSON 和 Node 7.47.0 的 SSE 通过[测试传输](bridge.py)把 SDK 请求体、键和重试次数送至实际 TLS。传输层收到完整首发回包后模拟丢失，两个 SDK 均自动重试一次，取回相同 ID、答案 42 和原用量。未模拟生成中途的物理断网。
- [另 10 组离线回放](extra.py)复用该次实机回包，合计覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 与 Node 6.34.0、7.47.0 的 JSON 和 SSE。各语言使用自己的夹具键，离线回放只核对 SDK 请求、重试和解码。
- 找回一次严格工具调用后按其原调用 ID 读取[已登记发行记录](../serve-storage-guard-release-20261216/issued.json)一次。回填后再次找回完整答案 792。测试还覆盖隔离租户、无回执、更新元数据、删除和跨接口冲突。
- [本机记录](unit.json.gz)含 50 项 C++、62 项 Python 回归与 41 项清单变异检查。首轮输出合同缺少稀疏检出的历史样本，保留原错误，补齐同一版本样本后该组 8 项全部通过。可选 nginx 仅检查配置与语法，实机使用原生入口。
- [原生流重建](offline.py)对照 4 份历史样本和 9 份构造样本。Python 与 Node 核对 79 个事件，覆盖跨分片 UTF-8、混合工具、旧函数、概率、拒答、多选和音频等。流不返回元数据，过滤后 JSON 空值在流客户端表现为空文本。音频为构造字节，未验证听感。

在本次提交运行 `python3 -IB docs/evidence/serve-chat-creation-receipt-20261217/verify.py` 可离线核对原始记录和 32 项反例。采集用脚本按运行时的 `build/` 相对位置留档。未包含密钥、SDK 安装目录或模型。原生源码与客户端工具可独立推进，下一综合发行再核对主备切换与回退。
