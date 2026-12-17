# Evals 分页结果归属与去重

2026-12-17，A08、A12、Q01、Q02，L1。仅更新客户端。原生服务、状态存储、设备 rev792 和回退包未改动。

## 结果

旧读取器只记每页的最后一个 ID。即使首尾游标正确，用户仍可能重复统计样本，或者把其他任务的结果加入当前报表。现在 Python 同步和异步、Node 在交出整页前校验全部记录。

- 定义、运行、输出三种集合的 ID 都要非空且在本次遍历中唯一。初始 `after` 在任意位置重现都拒绝。
- 运行属于同一评测定义，输出属于同一评测定义和同一运行。q4t 把输出、行号增量和计数作为[同一事务](../../../src/server/eval_execution.cpp)提交，每个源行只产生一个结果。行号需为非负安全整数，替换 ID 仍不能重复同一行。允许倒序和状态过滤造成的间隔。
- Python 从 SDK 请求绑定父资源。失败页不会消耗后续重试所需的 ID。两个调用方从同页继续时分支独立。Node 取响应地址，同时允许调用方[显式传入归属](../../SERVE_ACCESS.md)。自定义 fetch 隐去响应地址且未给出归属时，只能按第一条有效记录核对其他记录。
- 每次遍历仅保存已经见过的 ID 和行号，空间随行数线性增长。重新创建迭代器时从指定游标继续，调用方需要自行保留之前已经处理的集合。读取器无法从中间游标还原全部历史。

## 验证记录

| 对照 | 结果 |
|---|---|
| [原实现](base.txt)与[失败记录](old-suites.json.gz) | 四版 Python 各误收 36 次，两版 Node 各 17 次，累计 178 次。Node 原本已拒绝空 ID。统计为跨 SDK 和同步、异步入口的执行次数 |
| [独立包解压后回归](reader-suites.json) | Python 2.8.1、2.33.0、3.42.1、3.55.1 各 11 项通过。Node 6.34.0、7.47.0 分别验证 20 组身份场景、无 URL 显式归属、并行读取和 99 个不同历史回包 |
| [评分结果回放](archive-sdk.json.gz) | 复用[真实评测结果及单点变造](../serve-eval-pass-threshold-20261217/readers.py)。六版 SDK 各 38 次判定，108 次接受、120 次拒绝，与前版一致 |
| [类型用例](typescript.json) | TypeScript 5.9.3 严格检查两版 SDK 的调用点、旧式游标、显式父 ID 和错误类型反例。跳过第三方声明内部检查 |

## 独立交接

[独立包清单](standalone.json)包含四个读取器文件和 LICENSE。SHA-256 为 `b0c15e5121c8939c6b7b575c6a68815afb1e1d8daf717d29467172fa2fcf5b41`。
在对应提交的仓库根目录复核，可从同一棵文件树生成归档。

```bash
python3 -IB docs/evidence/serve-eval-page-identity-20261217/verify.py
sha256sum -c docs/evidence/serve-eval-page-identity-20261217/client-files.sha256
git -c tar.umask=0002 archive --format=tar --mtime=2000-01-01T00:00:00Z 'HEAD^{tree}' -- \
  LICENSE tools/serve_responses/eval_client.{py,mjs,d.ts,d.mts} | gzip -n -6 | sha256sum
```

独立包可以配合现有 q4t 服务使用。随包升级复用下一次综合发行的客户端核对窗口。未新增实机请求。
