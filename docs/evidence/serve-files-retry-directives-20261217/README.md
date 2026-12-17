# Files 缩页前尊重服务端等待指示

在 [Python](../../../tools/serve_responses/files_client.py) 和
[Node](../../../tools/serve_responses/files_client.mjs) 中，只有完整的 JSON 错误、
明确的 `503 file_list_memory_exhausted` 以及没有冲突的响应头才允许继续。
`X-Should-Retry` 缺省或单个 `true` 时仍须满足其余条件。值按大小写无关处理。
拒绝带范围头、混合媒体类型、重复字段、顶层伪错误码和达到 64 KiB 的错误正文。
此界限约束缩页资格，SDK 自身仍可能读入更大的诊断正文。

## 何时把错误交还应用

每次至多等待 1 秒，整个遍历最多缩小 5 次。`Retry-After` 按秒、
`Retry-After-Ms` 按毫秒，两者都只接受一到四位非负十进制整数。
没有等待指示时可以立即缩页。有多个指示、HTTP 日期、过长等待或非法值时，
客户端原样报告错误，不会提前重试。Python 异步任务和 Node 的 `signal`
均可取消等待。没有更改已交付的页、排序、筛选和最后一个成功游标。

Python 直接检查 SDK 收到的错误字节。Node SDK 会在 `asResponse()` 之前解析错误，
解析后已看不出重复字段。助手通过 `withOptions` 为当前读取创建独立客户端，
在它的 `fetchWithTimeout` 返回之后观察 503 字节，原样转发给 SDK。
不会修改调用方的客户端或替换其凭据。未观察到完整拒绝时保留原错误，
包括其他传输绕过该方法的情况。仅核验下列固定版本的 API Key 路径。

## L1 结果

使用[实机文件列表的拒绝和空页](../serve-file-list-memory-20261217/README.md)
构造[响应头和错误正文](cases.py)。四版 Python SDK（2.8.1、2.33.0、3.42.1、3.55.1）
的同步及异步入口，以及两版 Node SDK（6.34.0、7.47.0）使用本机模拟传输。
每次 GET 都核对租户路径、方法、页长、用途、排序和游标。

- 256 项对照中，修复前共 481 次 GET，修复后 296 次。179 次不合条件的续读和
  6 次本应取消的续读消失。等待 40 毫秒的 10 项此前都提前请求，修复后均等满。
- 50 项边界覆盖 1 秒、1,001 毫秒、65,535 字节、引号与空值。
  两组共 306 项，70 项按要求缩页，230 项返回原 503，6 项取消。
- [336 项续读](../serve-file-page-recovery-20261217/README.md)与
  [160 项成功正文对照](../serve-files-complete-pages-20261217/README.md)
  在当前源码重放，结果与原记录逐项相等。

`python3 -IB docs/evidence/serve-files-retry-directives-20261217/verify.py`
可检查[原始结果](results.json.gz)。使用现有 SDK 清单向 [run.py](run.py) 依次提供
清单路径与新输出目录，加 `--bounds` 单独执行边界组。
[Python](python_sdk.py) 和 [Node](node_sdk.mjs) 均不连接真实服务。
这些场景衡量错误处理，不代表线上请求比例或推理性能。
设备 rev794 和独立 Chat、Responses 包保持不变。
