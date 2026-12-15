# 固定 HTTPS 地址的双租户读取预检

适用于两个获准的只读账号访问同一个固定地址、按账号返回不同稳定文本的部署。只发出普通 GET，不切换目标、不跟随重定向，不接入模型。单账号用法和两次 GET 上限保持不变。

## 配置与操作

1. 按[单账号配置](../serve-private-record-preflight-20261215/README.md#运营方使用)准备一份私有策略。策略中的 scopes 需包含两个获准的租户范围。
2. 每个账号单独准备一份审核文件。两份审核文件必须绑定同一策略、CA 和引擎。scope、bearer 和预期正文的 SHA-256 必须分别不同。正文摘要需通过可信渠道独立取得。凭据只写入私有文件，不放进命令行、环境变量或 Git。
3. ENGINE 指向核验过的可执行文件，PRIVATE 指向账号材料目录。先做离线核对。

~~~bash
python3 -IB tools/serve_responses/private_record_probe.py \
  --engine "$ENGINE" --policy "$PRIVATE/policy.json" \
  --review "$PRIVATE/a.json" --peer-review "$PRIVATE/b.json"
~~~

收到 tenant_bindings_checked 仅说明两份本地材料符合约束。获准读取两个账号后，开发验证按设备租约执行，输出目录每次单独选择。

~~~bash
python3 -IB tools/evalscope/gpu_exclusive.py \
  --output .q4t-work/private-tenants-01/lease --nvml-session -- \
  python3 -IB tools/serve_responses/private_record_probe.py \
  --engine "$ENGINE" --policy "$PRIVATE/policy.json" \
  --review "$PRIVATE/a.json" --peer-review "$PRIVATE/b.json" --read
~~~

最多访问五次。先确认匿名 401，再用甲、乙、甲依次核对各自的原始正文，最后再次确认匿名 401。第二次读取甲是固定的切换检查。遇错即停，无自动重试。地址、账号、正文、令牌及私有摘要不进入输出。

| 状态 | 处理 |
|---|---|
| tenant_records_matched | 两份正文和首尾匿名拒绝均符合预期 |
| tenant_record_crossover | 正文与另一个获审账号的预期摘要一致。暂停该接入并检查缓存键、账号路由与权限 |
| record_mismatch | 正文与审核记录不一致。先核对记录版本，避免将普通内容更新误判为串读 |
| final_anonymous_denial_unconfirmed | 读取后无法确认匿名 401。公开响应和网络异常均需核查 |
| 其他错误 | 见[单账号状态说明](../serve-private-record-preflight-20261215/README.md#运营方使用)。任一凭据出现在正文中都无法通过 |

同一地址读回不同记录只能验证被测样本及切换顺序。两个账号是否属于不同真实租户、无法按其他对象 ID 跨租户读取、MCP 上游权限和分页等，仍需实际部署环境确认。若租户需要不同的固定地址，不要拼接或互换凭据。

## Thor 本机 L2

[12 项离线测试](units.log)通过。rev784 主包的原生读取器使用临时 TLS 证书、两个合成身份与真实的[发行记录](../serve-runtime-safety-release-20261215/issued.json)和[回归记录](../serve-provider-pages-20261215/all.log)。[11 个场景](observed.json)共 29 次回环 GET，其中 18 次带测试凭据。两方向串读、匿名可读、重定向、乙被拒及回显另一凭据均被拦下。临时私有目录已删除，[租约](exit.json)已释放。未启动模型、未访问真实账户、未改设备登记。

可在仓库根目录运行以下命令复核留存结果，不会访问网络。

~~~bash
python3 -IB docs/evidence/serve-private-tenant-reads-20261215/verify.py
~~~
