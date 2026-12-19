# 从原记录核对并行函数结果

[#896](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/896) · A01、A07、A08、A12、Q01 · L1
· [使用方法](../../APPLICATION_SERVICE.md#已存函数结果的续聊)

同名 `read` 并行调用两次，分别返回版本文本和分段内容。读回的 `function_call_output` 都有目标。
应用重新组装正文时可能省去 `call_id` 或传 `null`。在 `acf1aa149` 的创建和计数检查中，
只看新正文会因候选不唯一而拒绝已存结果。若调用方有同一所有者的原记录，
可用完整源码中的 `validate_stored_request` 先核对，再在本地副本上恢复目标并检查配对。
原请求、调用约束和结果不改写。既有正文入口维持原判定。

## [原生与 SDK 结果](observations.json.gz)

- 在 Thor 上使用与 1,157 项协议源码一致的[服务库](../serve-audio-source-routing-20261218/after-link.json)。
  [主机探针](probe.cpp)在隔离目录运行存储、会话、Responses 准备、计数准备、保存和读取逻辑，
  仅回答文字 `ok` 为合成。没有 HTTP 监听、模型推理、工具执行或实际 token 数测量。
- [22 种提交](cases.py)中，准备与计数的判定和归属逐条相同。两者均接受 11 组。
  保存后 9 组成功，8 组 400，5 组 409。明确提交冲突的目标或正文可以通过准备和计数，
  写入原条目时才会得到 409。新检查根据保留记录提前报告这两种冲突，
  即使用户只在评估相同正文将来能否保存。另一所有者没有原记录，省略目标时仍得到 400。
  最后复读首个会话，条目与起始记录一致。
- 同一批次按正序读会话页和 Responses 输入页，两页相同。四版同步 [Python](python_sdk.py) 和
  两版 [Node](node_sdk.mjs) SDK 在内存传输中各读两页。每页均以原样、省略、显式空值和倒序四种方式
  组装新请求，12 次读回和 48 份发送正文与预期一致。省略和换序由驱动明确指定，SDK 未自行丢字段。
- [两种检查方式](capture.py)各核对五个入口的 110 份正文。创建和计数各恢复 6 次合法提交。
  提供已核对的原记录后，合计 40 次确认可见关系、62 次拒绝、8 次需服务端确认。
  后者包括五个入口的单个新 ID 和压缩及两种会话写入中三个未知归属的并行组合。
  同一新 ID 在别处可能已有记录，本地不可据此断言归属。其余三个入口只核对本地合同，
  未逐一执行原生压缩和会话追加。上一组 [149 份输入和 8 份输出](../serve-history-item-ids-20261219/README.md)判定未变。

## 复审时补验原调用

[独立首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/897#pullrequestreview-6424117362)发现原调用比对将缺省的字段与显式默认值合并。
原生创建和计数准备都拒绝在已存 `function_call` 中新增或删除
`caller={"type":"direct"}`、`caller=null` 或 `async=false`，状态码为 409。
[8 组补验](presence.py)保留旧版 40 次通过。修正后五个入口共拒绝 30 次改写，
保留省略已完成状态和按 ID 引用的 10 次合法提交。只改完整函数调用的原记录比对，
自定义工具的会话投影维持原规则。原[54 项调用导入与 32 项项目工具回放](../serve-conversation-batch-results-20261217/README.md)
的判定和字段位置均与归档一致。

## 首次差异

首次 GET 携带 JSON `null`，原生返回 400，改为空正文后读回成功。驱动保留了该反例。
第一次区分新结果和旧结果时，之前已经保存的 `other` 在下一批被当作新 ID，
原生正确恢复了原调用，返回 200。改用互不相同的新 ID 后，歧义返回 400。
归档 `first` 保留原两条结果，以及限制同一记录只比对一次前的重复 ID 报错。
追加时的报错从 `items[3].call_id` 定位到 `items[3].id`，两次均拒绝，单测已固定位置。

## 复核和回退

```sh
d=docs/evidence/serve-projected-results-20261219
python3 -IB "$d/verify.py"
w=$(mktemp -d .q4t-work/projected.XXXXXXXX)
python3 -IB -c 'import gzip,json,sys; print(json.dumps(json.load(gzip.open(sys.argv[1]))["native"]))' "$d/observations.json.gz" > "$w/native.json"
"$Q4T_SCHEMA_PYTHON" -IB "$d/capture.py" "$w/native.json" bare > "$w/bare.jsonl"
"$Q4T_SCHEMA_PYTHON" -IB "$d/capture.py" "$w/native.json" retained > "$w/retained.jsonl"
python3 -IB "$d/verify.py" "$w/native.json" "$w/bare.jsonl" "$w/retained.jsonl"
```

正文检查需要[固定依赖](../../../tools/serve_protocol/requirements-schema.txt)。重新采集原生结果时，
按同版 `q4t_contract_probe` 的参数和库用 `probe.cpp` 替换入口编译，在可写的独立开发目录运行
`python3 -IB "$d/native.py" "$probe"`，程序在探针旁创建临时目录。SDK 脚本从标准输入读取
原生结果中的 `pages`，Node 另接收 SDK 目录与版本。回退到 `acf1aa149` 时保留显式 `call_id`，
并使用普通入口核对。服务、独立客户端和设备包均未改动。
补验可运行 `python3 -IB "$d/presence.py" native "$probe" > "$w/presence.json"`，
再用 `"$Q4T_SCHEMA_PYTHON" -IB "$d/presence.py" inspect "$w/presence.json"` 核对 40 组结果。
