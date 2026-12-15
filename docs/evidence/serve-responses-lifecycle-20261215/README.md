# Responses 流式读取与断点续读

2026-12-15，A07、A12、Q01、Q02 的 L1 客户端验证。服务保持停止，未改推理、HTTP 生产者、存储或设备登记。需要在调用工具前识别损坏事件的应用可以直接采用下列独立客户端。rev788 主备包的两个旧读取器仍有此缺口。

## 更新应用

在包含本次修改的仓库根目录执行。给归档固定时间并使用 Git 树，避免提交时间或合并提交号改变压缩结果。核对失败时保留原客户端。新目录可由应用独立选择，无需覆盖设备文件。

~~~sh
set -eu
mkdir -p build
bundle=build/q4t-readers-lifecycle.tar.gz
git archive --format=tar --mtime=2000-01-01T00:00:00Z "$(git rev-parse 'HEAD^{tree}')" -- LICENSE \
  tools/serve_responses/stream_client.py tools/serve_responses/stream_client.mjs \
  tools/serve_responses/stream_client.d.mts | gzip -n > "$bundle"
printf '%s  %s\n' 1928948f7feae8a117c6c24c481406113cad63d1e0301afe0cf7bd46af88969f "$bundle" | sha256sum -c -
target=$(mktemp -d build/q4t-readers.XXXXXXXX)
tar --no-same-owner -xzf "$bundle" -C "$target"
printf '%s\n' "$target"
~~~

Python 从解压目录下的 `tools.serve_responses.stream_client` 导入，Node 从同目录的 `tools/serve_responses/stream_client.mjs` 导入。按[调用说明](../../../tools/serve_responses/README.md)传原始请求。保留上一个客户端目录，以便切回。

## 异常与恢复

完整流从 0 连续计数，客户端不传游标也会校验。错误事件仍以原类型和详情上报。进度与序号矛盾时禁止使用该次工具结果，读取器抛出 `ResponseStreamProtocolError`，不发起存储补查。干净截断时才允许按原 ID 补查。中断后优先保留同一游标，按最后通过的位置续读。重新构造的游标可以证实后续序号，不能证明先前的进度状态。需要完整核验时从头读取已存的同一条响应，避免重新生成和重复调用工具。

## 复核结果

六版 SDK 使用进程内传输，Python 2.8.1、2.33.0、3.42.1、3.55.1 各跑同步和异步，Node 6.34.0、7.47.0 各跑一次。按 [rev788 主备清单](../serve-guardian-readers-20261215/registration/packages.json)逐文件验证两个随包模块均相同，再复用同一组旧版对照。独立版从上面的解压目录加载。输入来自三条命名空间工具与截断记录及本次主备各一条真实工具回填。只改故障用例的指定帧，正常流保留原字节。

| 每个客户端版本的回放 | rev788 随包版 | 独立版 |
|---|---|---|
| 100 次完整流，含 20 次正常 incomplete | 100 次保留原终态 | 100 次保留原终态 |
| 20 次干净截断后按原 ID 查询 | 20 次成功，位置为 1 | 20 次成功，位置为 1 |
| 470 次终帧前后序号或进度异常 | 470 次返回终态 | 470 次拒绝 |
| 40 次损坏前缀 | 40 次仍查询并返回成功 | 40 次拒绝，未查询 |

[逐次结果](observed.json.gz)记录状态、响应 ID、请求序列和公开游标。运行 `python3 -IB docs/evidence/serve-responses-lifecycle-20261215/verify.py` 可从原始记录重建 63 个输入并逐项比对。用 [replay.py](replay.py) 重新采集需传 SDK 路径表、原主备包根目录和本批工作目录，后者含 q4t-readers.tar.gz 及解压目录 client。未调用真实网络或重新启动模型，故障数仅描述注入用例。

直接单元回归通过 Python 105 项、Node 100 项。首轮标出了旧夹具中拼接终帧未编号、创建状态已结束和无游标跳到末帧的问题。保留负例并补上合法正例。保留已知 ID 的局部输出与完全不带序号的精简通知。单独验证同一游标跨中断后的重复进度、终态重放、排队转运行和异常不前移。

下次需要更新随包客户端的综合发行，按两份清单核对模块，复用原始流回放。当前未安排额外发行。
