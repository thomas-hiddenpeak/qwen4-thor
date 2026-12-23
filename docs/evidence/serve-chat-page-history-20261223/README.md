# 读取一页已存 Chat 时保留原历史与页位置

[#1461](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1461) · A01、A12、Q01 · L1 · [使用说明](../../SDK_METHOD_COMPATIBILITY.md#读取已存-chat-的单页消息)

以[旧提交](base.txt)和当前仓库的 Python 助手对照。复用[同名重建](../serve-chat-history-guard-20261217/README.md)的两个首条消息 ID 相同、正文不同的页面。
还核对[按原键查回](../serve-chat-creation-history-20261217/README.md)及之前的写入记录，7 条过期请求均为 409 且禁止自动重试。
这些是既有的服务器实测结果，本轮只改 Python 单页读取。

[回放](replay.py)使用内存传输，Python SDK 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步入口各做 9 例。
按请求条件选取旧标识 409 或新页 200。另有意替换返回页，核对读端能否识别错配。
这是模拟客户端在途修改和异常回包，未观察到原生服务接受过期标识。

| 每个入口的场景 | 修复前 | 修复后 |
|---|---|---|
| 新历史第一页、原历史已过期 | 分别读到新页、收到 409 | 保持不变 |
| 创建 SDK 副本期间，调用方把原标识改成新标识 | 查询并返回新历史 | 仍发原标识，收到 409 |
| 已发原标识，随后更改或删除条件，传输返回同名新历史 | 两次均返回新历史 | 两次均在读正文前停止 |
| 发送后追加游标，并收到错误的末页 | 返回末页 | 拒绝错页 |
| 发出请求后改标识或删游标，仍收到原先请求的合法页 | 误拒两页 | 分别返回正确的第一页和末页 |
| 大写标识 | 发出一次请求 | 请求前拒绝 |

每版实现共 72 例。候选 64 次模拟 GET，无额外尝试，8 例未发请求。未启动模型、未修改设备或独立包。
[结果](results.json.gz)中的第二列记录请求实际使用的标识，`a` 为原记录，`b` 为新记录，`b-after` 还含原游标。
[离线核对](verify.py)无需 GPU。要重新执行 SDK 回放，请从候选仓库根目录使用项目独占租约。
`sdk` 指向含上述四个 `python-版本` 键和解释器路径的 JSON，`schema` 为匹配的校验器环境的 site-packages。

~~~sh
stage=docs/evidence/serve-chat-page-history-20261223
out=.q4t-work/serve-chat-page-replay
python3 -IB tools/evalscope/gpu_exclusive.py --output "$out/lease" -- \
  python3 -IB "$stage/driver.py" "$sdk" "$schema" docs/evidence "$out/results.json"
~~~

脚本核对四版结果一致。正式比较使用带有[输入摘要](change-validation.json)的两份结果，按场景核对发送条件与响应判定。
