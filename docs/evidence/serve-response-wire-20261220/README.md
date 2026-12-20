# 校验 Responses 恢复的 HTTP 回包

[#964](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/964) · L1 · [用法](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端) · [取包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)

独立包 `5a8b05d4b93153ac5f4704a3f169e0a3c8dacf3100f076372d74344dda78caae` 在 SDK 消费恢复结果前核对原始响应。
回退包 [`c0d51522cae459e86db803e4ca91425e12659b232e7024cfb680f04c62281bfb`](../serve-recovery-identity-20261220/README.md)
需要另行核对状态、媒体类型、分段标记及 JSON 原文。两版都在首次 401 停止。
[两包](readback.json)各八个文件，仅 Python 与 Node 的 Responses 读取器变化。未更换 rev794。

## 复现与修正

在 [#961 的删除后读取](../serve-read-after-loss-20261220/README.md)之外，给旧版 beta GET 传入
完整成功正文，但改用 202、206 或在合法字段前放置冲突的 id、object、model、status。
十个入口的 60 组均被接受。对 SSE 另复现 120 组，旧版在 202、206 或非事件流类型下仍读到终态。
这两组反例均包含于下表，保留修复前后的[逐条观测](observed.json.gz)。

- 恢复请求要求 HTTP 200，拒绝 Content-Range 和冲突的长度与传输编码。API 错误仍由 SDK 交还。
- JSON 使用 UTF-8 和唯一对象成员。Python 在临时 SDK 请求上选择原始响应，核验后调用 SDK 解析。
  Node 在 SDK 解析前核验副本，原请求继续返回 SDK 对象。Node 会暂存这份 JSON 副本。
  未声明长度也核对编码。旧 SDK 对媒体类型做字面比较，Python 在解析期间规范化媒体类型，
  Node 仅为混合大小写调整当前请求的 `responsePromise`。升级 SDK 时要复核这些接口。
- SSE 在消费事件前核对响应头。失败会关闭响应，游标停在原位。未克隆事件流。
  传输层仍负责分块和压缩完整性。此项未证明每条事件在 SDK 解码前的原始字节正确。
  仅提供已解码对象的自定义适配器无法提供原始传输证据。

## 对照结果

[样本](cases.py)复用[原生 JSON 与 SSE](../serve-responses-creation-receipt-20261217/observation.json.gz)
及[既有游标](../serve-sdk-beta-recovery-20261219/cases.py)，另构造会话回执和通信反例。
[Python](wire.py) 四版同步、异步和 [Node](wire.mjs) 两版共十个入口，逐项核对调用次数、
请求目标、选择器、操作键及正文。均为内存传输。未创建、删除或取消设备上的业务。

| 一一对照的场景 | 新包结果 |
|---|---|
| 1,370 组普通和 beta JSON 读取、创建查回、取消以及会话写入查回 | 822 组旧误收已拒绝，62 组低层异常改报协议错误，16 组仍为协议错误 |
| 其余 JSON 对照，计入上行总数 | 18 组合法媒体类型恢复成功，另 182 组成功、60 组排队及 210 组 401、404、503 行为不变 |
| 300 组普通和 beta SSE 创建查回、按游标续读 | 240 组在消费事件前关闭，60 组正常流读到终态 |

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/966#pullrequestreview-6427524125)发现未带长度时漏查编码。
新增 240 组，包括无长度的 120 组错误编码，另有带长度、正常分块和合法类型的对照。
1,670 组中修复 1,062 组误收及 18 组媒体类型误拒。重放 [560 组写后读取](../serve-read-after-loss-20261220/README.md)、
[234 组身份对照](../serve-recovery-identity-20261220/README.md)以及[早期 420 组 SDK 观测](../serve-sdk-beta-recovery-20261219/README.md)，
逐项一致。写入助手按同版源码单独提供。

首次分级检查发现[项目示例测试](../../../tools/examples/test_response_project_receipt.py)的客户端替身
直接返回对象，缺少原始响应。已同步模拟 SDK 的原始响应与解析，补查[项目示例](../../../tools/examples/response_project_receipt.py)
直接消费的回答流。46 项测试通过，含首轮 206 不执行查询，以及回答 202 不记录新游标、
按原键查回后仍只读取一次资料。示例须从同一提交取得，未打入八文件包。

## 复核

运行 `python3 -IB docs/evidence/serve-response-wire-20261220/verify.py` 核对归档。
用[六版版本配置](../serve-discovery-interruptions-20261220/README.md#对照和复核)和
`--sdk 版本配置.json --directory 包目录` 重新回放。包目录应含 `old` 与 `new` 两个解压根目录。
在此提交运行或用 `--source` 指向此版读写器的仓库根目录。[清单](change-validation.json)登记输入与产物。
