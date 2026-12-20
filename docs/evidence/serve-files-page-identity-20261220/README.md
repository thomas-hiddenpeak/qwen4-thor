# Files 按首次拒绝和原始创建时间决定能否续读

[#1029](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1029) · L1 · [操作说明](../../APPLICATION_SERVICE.md#文件列表自动缩页)

从同一提交读取 [Python](../../../tools/serve_responses/files_client.py) 或 [Node](../../../tools/serve_responses/files_client.mjs) 及其仓库依赖。
[文件摘要](helpers.json)列出修改前后身份。回退至 `e12e18ffa` 后使用普通密钥，先检查原始创建时间，保留最后一个已确认的游标。
不更改服务、设备 rev794、响应码或 Chat 与 Responses 独立包。

## 复现与判断

[同一批场景](cases.py)使用[已留存的文件页与内存拒绝响应](../serve-file-list-memory-20261217/wire.json.gz)，修改时间、顺序、分页和拒绝位置。
[Python](probe.py) 2.8.1、2.33.0、3.42.1、3.55.1 分别测同步和异步，[Node](probe.mjs) 6.34.0 和 7.47.0 各测一个入口。
十个入口均使用模拟密钥。除不支持此选项的 Python 2.8.1 外，另八个入口还测工作负载身份。令牌交换和请求均为内存替身，没有使用真实账户。
每个入口和身份组合测 27 例，对照[修改前](before.json.gz)与[修改后](after.json.gz)的业务 GET，核对每页路径、参数、发送次数、交付的游标和最终结果。

| 差异 | 组数 | 结论 |
|---|---:|---|
| Node 工作负载身份在 401 后重发 | 10 | 两版各测首个请求、带游标首个请求、下一页、下一页缩页、带游标缩页。只返回该页第一次拒绝 |
| Node 将分数或下溢当作整秒 | 20 | 停在上一页。含接近安全整数上限、负数下溢、指数和极小小数 |
| Python 误拒精确整秒 | 70 | 小数与指数形式均按精确整秒比较并交付 |
| 原有判定与发送路径保留 | 386 | 包括正常分页、主动缩页、顺序颠倒、重复 ID、越界及非法类型 |

修复前合计 1,058 次业务 GET，修复后 1,098 次。70 次合法续读得到恢复，去掉了 10 次拒绝后重发和 20 次错误页后的续读。这里只统计业务请求。真实身份服务、设备和跨页快照未在此验证。
[原有回归](controls.json.gz)使用已有的[重试指示](../serve-files-retry-directives-20261217/README.md)及[完整响应](../serve-files-complete-pages-20261217/README.md)驱动重新采集。
306 组等待、取消、错误和缩页的调用路径及结论与旧记录一致，按原等待下限复核。160 组页面验证和读取次数一致，含 10,000 行长文件名。
Python、Node 单元各 4 项通过。

## 本机复核

在仓库根目录运行。使用支持 JSON 数字原文的 Node 22 以上。第二组命令需要已有的六版 SDK 路径 JSON。Python 项指向解释器，Node 项指向 openai 包目录。

```sh
python3 -B -m unittest tools.serve_responses.test_files_client
node --test tools/serve_responses/test_files_client.mjs
python3 -IB docs/evidence/serve-files-page-identity-20261220/verify.py
```

```sh
old=$(mktemp -d .q4t-work/files-previous-XXXXXX)
mkdir -p "$old/serve_responses" "$old/examples/js"
for ext in py mjs
do
  git show e12e18ffa:tools/serve_responses/files_client.$ext > "$old/serve_responses/files_client.$ext"
done
cp tools/examples/js/node_transport.mjs "$old/examples/js/"
python3 -IB docs/evidence/serve-files-page-identity-20261220/verify.py --sdk "$SDK_ENVIRONMENTS" --previous "$old/serve_responses"
```
