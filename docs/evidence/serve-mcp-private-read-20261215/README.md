# 私有 MCP 工具目录和项目记录预检

2026-12-15，A11、A12、Q01。面向已获审核的 HTTPS MCP 连接器。适合用于接入前检查账户能看到哪些工具，以及能否读到受审的单份文本。使用[设备登记主包](../serve-reader-provider-release-20261215/issued.json)自带的 MCP 工作进程。无需加载模型，无需安装网关。

## 操作员准备

入口为 [private_mcp_probe.py](../../../tools/serve_responses/private_mcp_probe.py)。策略、审核和凭据文件保存在私有目录，当前用户所有、单硬链接、普通文件，权限 0600。不要把账号、记录内容、令牌或私有策略提交到仓库。

- 按现有 MCP 部署合同配置 policy.json。指定 kind 为 connector_id 的固定 HTTPS 地址，transport 为 http 或省略。给出 id、generation 和明确批准的 scopes。这里的 http 表示远程 MCP 传输方式，实际 URL 必须使用 HTTPS。供应商原生适配器和隧道有独立的授权流程。
- fetch 显式指定 allow_http=false、max_redirects=0、timeout_ms 为 1 到 10000 的整数和 ca_file 的绝对路径。CA 是不超过 2 MiB 的普通文件。配置获准的主机、网络和端口。原生策略解析器与读取进程仍会检查部署限制。
- 每个账号提供一份独立审核的 JSON 文件。所有摘要均使用 64 位小写十六进制 SHA-256，须由受信任的独立渠道提供。禁止把首次网络观测当作审批依据。

| 审核字段 | 含义 |
|---|---|
| version | 整数 1 |
| connector_id、generation、scope | 与同一策略目标及其授权范围精确匹配 |
| uri | 要读取的 MCP 资源 URI，必须返回同一 URI 的单份 text，非空且最多 64 KiB |
| bearer | 只读令牌原值，不带 Bearer 前缀 |
| engine_sha256、policy_sha256、ca_sha256 | 引擎、策略文件与 CA 的原始字节摘要 |
| catalog_sha256 | 核验完整工具定义数组，含所有页的输入 schema、说明和权限声明。按工具 name 排序，对象键排序，UTF-8 紧凑 JSON，不转义非 ASCII 字符，结尾不加换行。可对已审核的数组使用入口模块的 catalog_digest 函数 |
| record_sha256 | 期望的资源正文 UTF-8 字节摘要，包含原始空格和换行 |

在源码根目录运行，ENGINE 指向审核过的 q4t 可执行文件，PRIVATE 指向本地私有目录。

~~~bash
python3 -IB tools/serve_responses/private_mcp_probe.py \
  --engine "$ENGINE" --policy "$PRIVATE/policy.json" --review "$PRIVATE/a.json"
~~~

默认离线结果为 mcp_binding_checked。此时仅完成文件、策略与身份核对。双账号时，增加 --peer-review "$PRIVATE/b.json"。两个账号共用引擎、策略、CA、连接器、代次和同一资源 URI，各自使用不同的 scope、凭据和预期正文。工具目录按账号独立审核。

取得对上述目标和记录的读取授权后，开发验证可用下列双账号命令。单账号移除 --peer-review 及其参数。每次使用独立的空输出目录。

~~~bash
python3 -IB tools/evalscope/gpu_exclusive.py \
  --output .q4t-work/private-mcp-01/lease --nvml-session -- \
  python3 -IB tools/serve_responses/private_mcp_probe.py \
  --engine "$ENGINE" --policy "$PRIVATE/policy.json" \
  --review "$PRIVATE/a.json" --peer-review "$PRIVATE/b.json" --read
~~~

先对工具目录和资源分别匿名发起交换。只有两次均明确得到上游 HTTP 401 或 403 才发送凭据。按甲或甲、乙、甲的顺序检查，最后复核匿名拒绝。每个账号先合并工具目录的全部页并核对摘要，再对审核的 URI 发一次 resources/read。全程不发送 tools/call，不执行模型生成。每次交换使用独立的工作进程，不跨账号复用会话。凭据只经私有文件和本地套接字传入。

单账号最多 6 次、双账号最多 10 次 MCP 交换。每次包含独立初始化，目录可分页，每个目录最多 32 页、256 个工具。交换次数包含前后匿名检查，实际 HTTP 次数还取决于初始化、传输协商和分页。每次工作进程的响应期限为配置超时加 3 秒。固定目标限制会禁止改投另一条路径。远端若分配会话，按其自身策略过期。明确失败或结果不确定即结束，不重放读取。

| 状态 | 解释 |
|---|---|
| mcp_record_matched、mcp_tenant_records_matched | 指定目录、文本、账号顺序和前后匿名拒绝均匹配 |
| anonymous_denial_unconfirmed、final_anonymous_denial_unconfirmed | 未能确认前置或收尾拒绝。连接失败、404、公开目录等都不能证明权限正确 |
| catalog_unavailable、catalog_mismatch | 目录、续页或权限与审核不符。当前账号不会继续读取正文 |
| resource_binding_mismatch、tenant_record_crossover | 资源标识、数量或归属异常，应停止该接入并核对路由与缓存 |
| authorized_read_failed、invalid_record、record_mismatch | 读取失败、正文无效或内容与预期不符 |
| preflight_failed | 本地材料、传输或原生协议异常。也可能已发起过读取，需核对上游后再决定是否重试 |

## 本机实测

[11 项离线测试](units.log)与 [17 个 TLS 场景](observed.json)通过。Thor 的 rev786 主包使用两个临时身份和临时 CA，经回环访问真实的[发行回执](../serve-reader-provider-release-20261215/issued.json)和[交付条件](../serve-reader-provider-release-20261215/registration/conditions.json)。合计 170 个本地 HTTP 请求，含初始化和错误场景，21 次访问第二页，18 次发起资源读取。第二页权限变化或游标重复时未继续读正文。串读、同正文异 URI、多份内容、凭据回显和断流均未被当作成功。断流现场只收到一次资源读取。

[租约](exit.json)已释放，临时私有目录已删除。没有访问外部供应商、真实账号或设备服务。这里覆盖 MCP 工具目录翻页，不能据此证明供应商搜索结果的翻页、所有记录的访问权限、原生供应商 OAuth 或模型驱动的工具闭环。私有账号验收继续保留。固定 HTTPS GET 另见[原有预检](../serve-private-tenant-reads-20261215/README.md)。

在仓库根目录可离线核对全部请求序列、租约和文件身份。

~~~bash
python3 -IB docs/evidence/serve-mcp-private-read-20261215/verify.py
~~~
