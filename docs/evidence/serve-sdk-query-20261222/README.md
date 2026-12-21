# SDK 构造请求期间保持原查询条件

2026-12-22 · [#1255](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1255) · L1 · [单次写入](../../SDK_METHOD_COMPATIBILITY.md#单次写入)

普通和 beta 请求可以指向同一 ID。读取、按键查回、取消或删除时，应从原操作恢复选择器。清空 SDK 及其底层 HTTP 客户端的默认查询，逐次显式传入投影、游标和过滤条件。若已失联，先核对原租户、目标、请求和回执。404 本身无法证明删除成功。

## 复现与结果

由四版 Python SDK 的同步与异步密钥提供器在构造请求时设置 HTTP 参数。两版 Node SDK 在取得 Promise 后修改原先为空的 `defaultQuery`。普通请求加入 `beta=true`，beta 请求加入额外的 `include[]`。比较内存传输收到的实际方法、路径、查询、选择头、操作键、重试次数与只查回标志。没有访问业务服务或启动模型。

[原版](before.json.gz)和[新版](after.json.gz)各 920 次。普通与 beta 各有两种多代理选择，覆盖 GET 投影、续读、按键查回、取消和单次删除。另核 Evals 与会话查回、Files 首次分页。每组各有四种条件。

| 条件 | 原版 | 新版 |
|---|---|---|
| 显式选择 | 230 次各发一次，收到原始 404 | 一致 |
| 失联 | 230 次各发一次，不自动重试 | 一致 |
| 已有默认查询 | 230 次都未发送 | 一致 |
| 构造时改变查询 | 212 次语义改变，8 次仅顺序改变，8 次相同，2 次未发送 | 186 次发送前停止，44 次完整保留原请求，各发一次 |

Python 在请求构造前后复查。Node 使用独立的查询对象，会话查回沿用现有的最终 URL 检查。项目查询另测两轮请求和离线重开。这里未覆盖任意自定义传输在收到请求后自行改写内容。

* [复核脚本](verify.py)读取两份冻结记录。用 `python3 -IB docs/evidence/serve-sdk-query-20261222/verify.py` 复核。
* [采集器](collect.py)调用 [Python](probe.py) 与 [Node](probe.mjs)。从仓库根目录依次传入本地 SDK 映射、解包后含同版写入与 Files 助手的 `tools/serve_responses` 目录和新的 gzip 输出路径。映射中的 Python 值是解释器，Node 值为包目录。Python 2.x SDK 使用 httpx，3.x 使用 httpx2。
* [关联回归](cross.py)依次接收仓库根目录、同一映射及含 `old` 和 `new` 的解包目录。需补上各自源码中的 compact 和 program 辅助模块。[结果](cross.txt)保留 1,224 项选择器、72 项 Evals 认证及两侧各 84 项边界对照。旧 Node 脚本要求非法路径先报 Beta 头错误。两版 SDK 在基线与候选都先报 `Invalid response ID`，复现原断言失败后仅对两条点路径核对该错误，仍须零发送。未改历史证据。
* [针对性单元测试](tests.txt)含 Python 169 项、Node 145 项，另有四版 Python 和两版 Node Evals、两版 Node 项目查询。服务、设备和吞吐不在此次验收范围。

## 首审修正

[首版](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/7a503d2461a1b47de5d7d32eedca5aef13be4fa5)通过原 920 对检查。[独立首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1256#pullrequestreview-6448648270)另指出两种构造时序。把 `--review` 追加到采集命令，对[首版](first-review.json.gz)和[修订版](reviewed.json.gz)各收集 480 次。对照使用各自的两个解包目录和配套源码。

* Python 184 次。HTTP 客户端仅在组装时加入参数并在返回前还原。首版有 168 次改变了查询。现按 SDK 的显式参数编码结果和已组装 URL 核对，重复字段保留值顺序，仅有内嵌查询时核对原拼写。168 次均在发送前停止，另 16 次按原条件发送。
* Node 276 次。6.34.0 复制时丢失动态密钥提供器，7.47.0 复制时可能重新采用轮换前的静态值。首版共 115 次未使用预期的测试值。现保留提供器或当前静态值。46 次取值失败全部零发送，取值与查询变化相遇时 1 次在发出前停止，其余按原请求各发一次。另有两次 Files 的 GET 因共享 Fetch 选项改成 HEAD，修正后仍为 GET。保留实际调用次数和匹配结果，不保存认证内容。项目查询仍按原约束使用固定身份。
* Files 20 次跨页遍历。十个正常遍历均取得两页。第二页组装时临时加入查询，Python 八次均保留第一页并在发送前停止。首屏后更改共享选项时，两版 Node 均使用原方法、过滤条件和第一页返回的游标取得第二页。
* [失联后显式读取](../serve-loss-read-index-20261222/README.md)用本提交完整源码和六版 SDK 重放，[1,420 对](loss.txt)均与原观测一致。确认当前能否读取，仍不能单凭可见性推断是哪次写入生效。

## 获取与回退

* [八文件独立包](readback.json) `c1bc5a646b7c1a967642856530187e85e22501bcf14fc9de2e330706401edbf8` 按[交接命令](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)核对。写入、Files、两轮查询须另取同提交的[完整源码](helpers.json)。
* [Evals 五文件包](eval-readback.json)在本次提交按下列命令生成。已有包只验摘要。失败时保留现场，勿使用摘要不符的文件。
* 回退使用 `a1e78908ec182f33eb42dad15320352eba853df3` 的源码、[八文件包](../serve-managed-interruptions-20261222/README.md) `c05b89daa358` 和 [Evals](../serve-sdk-operation-headers-20261221/README.md) `5aed83ddcea0`，每次使用新的空默认查询客户端和传输。已签发的检查点保留原包和原请求。设备 rev794 不变。

```bash
id=c4fb4dadf32d4f4ac80cf6a0d0deabadc98a71fc12dc75727088928ff1e9a04f
mkdir -p "build/clients/$id"
out="build/clients/$id/q4t-eval-readers.tar.gz"
if ! test -e "$out"; then
  (set -o noclobber -o pipefail
   git -c tar.umask=0002 archive --format=tar --mtime=2000-01-01T00:00:00Z 'HEAD^{tree}' -- LICENSE tools/serve_responses/eval_client.{py,mjs,d.ts,d.mts} | gzip -n -6 > "$out")
fi
printf '%s  %s\n' "$id" "$out" | sha256sum --check
```
