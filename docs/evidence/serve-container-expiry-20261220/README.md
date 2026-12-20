# 容器闲置期限的写入与续期

[#1033](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1033) · 2026-12-20 · Thor L2 · 服务源码。
基线 `0a0cde358e1f62a45742fbafc3ec6ffe035a8946`。[客户端用法与轮询注意事项](../../SDK_METHOD_COMPATIBILITY.md#容器与文件生命周期)

## 复现和结论

用原始 JSON 向 `POST /v1/containers` 发送下列请求。提前转换为双精度数会丢失故障条件。

```json
{"name":"scope","expires_after":{"anchor":"last_active_at","minutes":1.00000000000000001}}
```

原处理器收到分数时，可能先舍入再检查是否为整数。旧版还会在存储层判断超限前准备文件。
新建时先核对原始整分钟和当前对象存储的生存期上限。存储进程继续在事务提交时复核时间。
现有状态的读取、续期、过期和删除路径保持原样。

| [原生存储探针](probe.cpp)的 [23 组输入](conditions.py) | [原结果](before.txt) | [新结果](after.txt) |
|---|---|---|
| 舍入后看似整分钟的 5 个分数 | 每次写入 2 个对象，回读可见 | 400，均无新对象 |
| 默认值和 4 个合法值 | 20、1、1、25 和 43200 分钟 | 值与工作区期限均一致 |
| 10 个既有拒绝 | 400，其中 2 个到存储层才被拒绝 | 400，均返回参数 `expires_after.minutes` |
| 带缺失文件的 3 个请求 | 均为 404 | 2 个错误期限先返回 400，合法期限仍为 404 |

结果前两列为 HTTP 状态码与对象数增量，随后是读回的分钟数及工作区到期时间与最后活动时间之差（秒），或错误码与参数。
另查 ChatKit 的整数边界、Realtime 的秒数、Batch 的文件有效期与向量库的天数，均已有输入校验。该项为源码核对。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1034#pullrequestreview-6429982036)指出超限的正整数也会收到整数类型提示。
保留[首轮记录](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/9e3442276de124bd5d4d89b71defd08d2e90430e/docs/evidence/serve-container-expiry-20261220/tls.json)。
最终版本先区分类型再比较上限。6 个 HTTPS 超限请求均提示 43200 分钟，自定义配置的 C++ 回归提示 2 分钟。

## 验收路径

* [C++ 回归](units.txt)覆盖 179 秒的非整分钟配置、缺文件优先级、私有文件重开以及到期后保留元数据。
* [真实 HTTPS](tls.json)使用生产入口、文件和容器处理器、原生对象存储及模拟的父进程准入。
  [驱动](business.py)先在旧版创建 2 个工作区，再从关闭的存储复制到候选执行 27 次业务请求，
  再重开执行 11 次。旧版误收的一条记录仍能续期。另核对默认期限、上限、错误字段、列表、跨租户拒绝、删除和删除后读取。
  40 次业务请求不含就绪探测。无模型启动。
* [同一独占租约](lease.json)覆盖全部 HTTP 检查，命令省略本机锁路径并替换登记目录。
  三组进程和端口均已释放，rev794 登记及 13 份保护状态未变。
* 生产程序继承[前一组链接输入](../serve-upload-integers-20261220/native.json)，
  1,157 项来源中变化 3 项，按依赖重编 410 个对象。入口重编 22 个对象后摘要与前一版相同。
  `native.json.gz`、`sources.json.gz` 和 `ingress.json.gz` 保留构建清单。旧版使用已验的 Files 服务夹具和本次新编的探针。
  在此提交运行 `python3 -IB docs/evidence/serve-container-expiry-20261220/verify.py` 可离线复核。

## 交付

仅源码已验。rev794 和回退至 `0a0cde358` 的服务仍需调用方检查整数和配置上限。
不改存储格式。下一次适用的综合发行在主备包间重验已有工作区续期、错误优先级和租户隔离，保留失效记录的原有保护。
