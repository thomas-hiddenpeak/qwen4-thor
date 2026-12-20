# 按创建键复核上传会话和完成文件

[#1027](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1027) · L1 · [调用示例](../../SDK_METHOD_COMPATIBILITY.md#按创建键核对上传) · [服务要求](../../SERVE_ACCESS.md#文件和分片丢失响应后的查回)

取同一提交的 [Python](../../../tools/serve_responses/write_client.py)、[Node](../../../tools/serve_responses/write_client.mjs) 和 [声明](../../../tools/serve_responses/write_client.d.mts)，按[文件摘要](helpers.json)核对。
只从源码交付。rev794 双包均没有创建回执。入口和引擎混用、原键或创建原件缺失、支持情况不明确时停用查询。回退到 `e7c30c481` 的三个文件后保留未决状态，手工核对原始响应。

## 使用边界

只向原租户的 `/v1/uploads` 发送一次 JSON，在原创建请求上增加 `q4t_replay_only: true`。沿用原创建键。入口与存储依赖分别见[原生 POST 与查回](../serve-file-recovery-20261217/business.py)和[取消回包丢失后的查询](../serve-upload-cancel-lookup-20261219/README.md)。
原生引擎在查回前核对包含 MIME 参数的创建身份。助手核对公开的 Upload 和 File 字段，按当前原生 v1 形状严格读取，遇到新增字段需复核。未完成时不能带 `file`，包括显式 null。
文件 ID 只能按原生格式检查。若另外持有预期 ID、分片或文件原件，还要独立核对 ID 和下载摘要。只有状态无法证明写入者、分片顺序、MD5、文件内容或当前可下载性。

## 六版 SDK 回放

[用例](cases.py)重放[六份创建和取消记录](../serve-upload-cancel-lookup-20261219/observation.json.gz)和[真实完成文件](../serve-upload-media-parameters-20261212/thor.json)的字段。到期、矛盾、HTTP 失败及断线由内存传输构造。未运行服务或模型。
[Python](probe.py) 2.8.1、2.33.0、3.42.1、3.55.1 分别测同步和异步，[Node](probe.mjs) 6.34.0、7.47.0 分别测一次。使用内存传输，调用端启用重试和跟随跳转。

| 观察 | 组合数 |
|---|---:|
| 当前状态符合原件 | 220 |
| 拒绝错误状态、响应头、重复键、数字舍入、文件错配或时钟矛盾 | 430 |
| 未发送，能力或原件缺失、冲突 | 60 |
| 重定向、认证失败、冲突、限流、服务错误或丢包时均未重发 | 80 |

[实测记录](observed.json.gz)的 730 次发送均只含一次原操作查询。另以旧手册的 ID、状态、空文件判定重放其中 170 组，保留 60 组有效取消，修复 110 组误确认。异步对照沿用旧同步示例的判定。反例占比不能外推到生产。
传输模拟器在检查跳转设置后交付原始 307 和 308。Node 实际 Fetch 在 `redirect: "error"` 时可能只给出连接错误。两种情况都应保持未决。

[首轮独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1028#pullrequestreview-6429782467)后，在 `fc42ca038` 上[追加 40 组原件检查](first-numeric.json.gz)。其中 16 组在 Python 把整值小数误判成非法创建参数。修复后 40 组均符合预期，计入表内。原始回包仍按数字原文核对。
本机单元测试 Python 22 项、Node 21 项通过。[类型样例](types.mts)对两版 SDK 通过严格类型检查，包括缺键、缺原 ID 选择、错误到期锚点和未完成时读文件的反例。

## 复核

从仓库根执行，需 Python 3.10 以上和支持原始 JSON 数字的 Node 22 以上。第二组命令使用包含六版 SDK 路径的本地 JSON。Python 项指向解释器，Node 项指向 openai 包根目录。旧版目录只读使用。

```sh
python3 -B -m unittest tools.serve_responses.test_write_client
node --test tools/serve_responses/test_write_client.mjs
python3 -IB docs/evidence/serve-upload-receipt-client-20261220/verify.py
```

```sh
old=$(mktemp -d .q4t-work/upload-previous-XXXXXX)
for ext in py mjs d.mts
do
  git show e7c30c481:tools/serve_responses/write_client.$ext > "$old/write_client.$ext"
done
python3 -IB docs/evidence/serve-upload-receipt-client-20261220/verify.py --sdk "$SDK_ENVIRONMENTS" --old "$old"
```
