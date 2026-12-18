# 2026-12-18 Chat 图片和 PDF 的共用输入预算

[交付范围](../../DELIVERY_QUEUE_2026-12-12.md) · [校验说明](../../../tools/serve_protocol/README.md) · [复核入口](change-validation.json)

在 `c2c708477` 上，原生服务把声明为 `image_url` 的内联图片和 PDF 一起计费，配套 Validator 只计了 PDF。现在按原始分段的顺序计算解码后的字节数。同一来源重复出现时逐次计入。视频展开后的展示帧不重复收费。外部 URL 和文件 ID 只计来源数，不访问网络或客户文件。真实大小、部署方设置的更小限额和内容解码仍由服务端验证。

## L1 结果

[原生探针](probe.cpp)链接[上次核验的原生库](../serve-audio-source-routing-20261218/after-link.json)，先调用来源解析，再用同一个 FileInputBudget 执行 ReadLocalFileInput。对已知内联内容核对原生计数与拒绝位置。三个小样本使用真实 [PNG](../../../tests/fixtures/file_images/original.png)、[JPEG](../../../tests/fixtures/file_images/original.jpg) 和 [PDF](../../../tests/fixtures/file_nested/page.pdf)。大样本用填充字节构造，检查的是来源预算，不做媒体解码或推理。

| 来源 | 原生结果 | 原校验误收 | 修复后误收 |
|---|---|---|---|
| 小样本、重复来源、含远程 URL 与文件 ID | 已知内联部分分别 1,478、1,508、754 字节 | 0 | 0 |
| 全部为图片、图片加 PDF，均为 50,000,000 字节 | 接受 | 0 | 0 |
| 4 组 50,000,001 字节，含裸 Base64 与两种来源顺序 | 413，未计入超额项 | 44 | 0 |

共 9 组样本，每组核对 11 种校验方式。5 种请求校验覆盖视觉 schema、OpenAPI 内嵌和引用的 Chat 与 preflight。6 种读回校验覆盖应用 schema、OpenAPI 和 Python 存储校验器，每种检查仅有公开分段与同时提供原分段两种表示。55 次有效判定保持不变。另有 6 组 113 项受影响的回归测试通过。

[位置检查](paths.py)在 OpenAPI 的独立副本上将预算设成 8 字节，分别交换图片与文件顺序。初次探针假设只存在一个底层错误，Chat 的多个候选分支会给出相同字段。现保留[每条原始路径](paths.json)，检查全部指向首个超额项。对含联合类型的请求，顶层错误可能只指向根或 request。可逐层查看 ValidationError.context 中的 image_url.url 或 file.file_data。

## 使用与边界

使用此版仓库的 `tools.serve_protocol.check_contract.load_validators()`、配套 Validator 或 `stored_messages_validator()`。通用 JSON Schema 库不会执行项目扩展。已存消息按可见页验证，原生请求按整批验证。独立客户端的完整历史读取另有 32 MiB 累计 JSON 限制。25 MiB 音频或 50,000,000 字节文件仅 Base64 正文已超过这一限制，未复现跨页超额读回。本次不改客户端包、设备状态或既有限额。

在仓库根目录运行 `python3 -IB docs/evidence/serve-chat-history-media-budgets-20261218/verify.py`，无需再次分配大样本。[矩阵](matrix.py)保留构造方式和逐项输入摘要。需要复现时，在独立的 build 阶段目录使用 link.py 快照与同一份已核验的原生库，按前后两个版本生成判定。前后使用相同的请求和原生观察。没有运行完整发行、GPU 测试或长稳。
