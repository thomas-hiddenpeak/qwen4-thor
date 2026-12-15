# 私有项目资料的只读接入预检

2026-12-15，L2 本地 TLS 检查通过。使用 rev784 登记主包的原生 HTTPS 读取进程。没有访问外部地址、云账户或正在运行的业务服务。没有启动模型。

[公开资料验收](../serve-public-project-provider-20261213/README.md)用真实 Git 对象复核公开提交，保存过完整上游正文。私有记录使用独立的[预检入口](../../../tools/serve_responses/private_record_probe.py)。默认离线，只核对原生策略、作用域、文件权限及摘要。明确启用读取时，匿名请求必须先收到可确认的 401，才发送一次携带凭据的 GET。只有响应字节与运营方事先确定的稳定记录摘要一致才返回成功。

## 适用范围

此检查面向托管 Shell 策略中的单个固定 HTTPS 地址。使用原生策略解析和原生资源读取进程。凭据仅从私有文件读入，借助本地套接字交给读取进程。CA 使用已核对过的同一份字节。命令仅输出固定状态及是否自动重试，不输出地址、账号、令牌、响应正文或记录摘要。运营方仍需保护本地私有文件和访问该端点的授权。

本项在模型和客户请求之前执行。它只检查目标地址、信任和凭据能否读到约定的字节。真实租户的访问边界、账号权限、分页、MCP 连接器业务和模型工具调用仍需对应环境验收。动态记录或以 403、404 隐藏资源的供应商需按其实际合同另行验证。

## 运营方使用

仅在获准的部署环境中使用。将策略和审核文件放在私有目录中，均为当前用户所有、单硬链接、非符号链接的普通文件，权限可用 0600。不要把私有材料放入 Git 或命令参数。

- `policy.json` 使用既有 q4t 托管 Shell 网络策略格式。指定确切的 HTTPS endpoint、scopes 和 fetch。fetch 明确指定 `allow_http=false`、`max_redirects=0`、1 到 10000 毫秒的 timeout_ms 和 ca_file 的绝对路径。使用常规 CA 文件，最多 2 MiB。地址不可携带查询和片段。
- `review.json` 是下表所列字段组成的 JSON 对象。摘要均为 64 位小写十六进制 SHA-256。审核值由运营方通过可信来源独立取得。不要用首次网络响应自行填充预期值。

| 字段 | 内容 |
|---|---|
| version | 整数 1 |
| scope | 获批的租户范围，须包含在策略 scopes 中 |
| bearer | 该记录的只读凭据，原值不带 Bearer 前缀 |
| engine_sha256 | 获准使用的 q4t 可执行文件摘要 |
| ca_sha256 | CA 文件原始字节摘要 |
| policy_sha256 | policy.json 原始字节摘要 |
| record_sha256 | 预期文本正文的字节摘要，保留换行和空白，非空，最大 64 KiB |

以下命令假定 ENGINE 指向已核验的可执行程序，PRIVATE 为私有目录。第一条只在本机检查绑定。第二条需要本次真实读取授权，按开发验证规范使用独立输出目录和 GPU 租约。两次均不会创建或改写业务包。

```bash
python3 -IB tools/serve_responses/private_record_probe.py \
  --engine "$ENGINE" --policy "$PRIVATE/policy.json" --review "$PRIVATE/review.json"

python3 -IB tools/evalscope/gpu_exclusive.py \
  --output .q4t-work/private-source-01/lease --nvml-session -- \
  python3 -IB tools/serve_responses/private_record_probe.py \
  --engine "$ENGINE" --policy "$PRIVATE/policy.json" --review "$PRIVATE/review.json" --read
```

| 状态 | 含义 |
|---|---|
| binding_checked | 本地绑定通过，TLS 连接、权限与内容尚未验证 |
| anonymous_denial_unconfirmed | 无法明确证实匿名 401，包括公开可读、403、重定向、超时或 TLS 失败。未发送凭据 |
| authorized_read_failed | 读取器未交付可用的授权文本，包括拒绝访问或上游回显令牌 |
| invalid_record、record_mismatch | 正文无效或摘要与期望不符 |
| preflight_failed | 私有输入、原生检查或进程交互失败。若已进入读取阶段，先核对上游记录 |
| record_matched | 已确认匿名 401，随后携带凭据读到期望记录 |

## 本机验收

[单元测试](units.log)通过 9 项。[回环服务](loopback.py)以每次运行随机生成的测试凭据、正文、路径和临时证书连接登记引擎。测试校验两路输出，离开临时目录后确认已删除。OpenSSL 命令仅用于测试证书。预检复用 Python 标准库和项目已有读取器，正常 LLM 服务没有新增依赖。

[10 个场景](observed.json)共收到 12 次 GET。离线检查及错误租户没有发起连接。公开响应、403、重定向与超时只发出匿名请求。其余四组各先匿名请求再使用一次凭据，分别验证读到目标、上游拒绝、返回内容不匹配、回显凭据。无重试。

[租约](exit.json)约 3.18 秒，5 次 NVML 查询均未见计算进程。采样不能排除短于间隔的干扰。复核命令仅检查已有记录。

```bash
python3 -IB docs/evidence/serve-private-record-preflight-20261215/verify.py
```
