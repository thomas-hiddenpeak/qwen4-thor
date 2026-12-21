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
* [针对性单元测试](tests.txt)含 Python 168 项、Node 145 项，另有四版 Python 和两版 Node Evals、两版 Node 项目查询。服务、设备和吞吐不在此次验收范围。

## 获取与回退

* [八文件独立包](readback.json) `68bd9a4830ccc31fe9342647b848634649f095108f7f03f9fcfcb531e2938eb5` 按[交接命令](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)核对。写入、Files、两轮查询须另取同提交的[完整源码](helpers.json)。
* [Evals 五文件包](eval-readback.json)在本次提交按下列命令生成。已有包只验摘要。失败时保留现场，勿使用摘要不符的文件。
* 回退使用 `a1e78908ec182f33eb42dad15320352eba853df3` 的源码、[八文件包](../serve-managed-interruptions-20261222/README.md) `c05b89daa358` 和 [Evals](../serve-sdk-operation-headers-20261221/README.md) `5aed83ddcea0`，每次使用新的空默认查询客户端和传输。已签发的检查点保留原包和原请求。设备 rev794 不变。

```bash
id=9b37a5553182cca824ae0ee4dc91436668e25055d2959e9bceadb52e8e58f972
mkdir -p "build/clients/$id"
out="build/clients/$id/q4t-eval-readers.tar.gz"
if ! test -e "$out"; then
  (set -o noclobber -o pipefail
   git -c tar.umask=0002 archive --format=tar --mtime=2000-01-01T00:00:00Z 'HEAD^{tree}' -- LICENSE tools/serve_responses/eval_client.{py,mjs,d.ts,d.mts} | gzip -n -6 > "$out")
fi
printf '%s  %s\n' "$id" "$out" | sha256sum --check
```
