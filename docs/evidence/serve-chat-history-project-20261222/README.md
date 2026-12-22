# 同一条 Chat 历史使用同一项目配置

[A01、A07、A12、Q01 · #1351](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1351)。
[用法与故障处理](../../SDK_METHOD_COMPATIBILITY.md#从同一项目读取-chat-历史)。

## 取用与回退

[八文件包清单](readback.json)的 SHA-256 为
`c772d3528d2d30e0bc3e9cbd5abf9b5fb02bfc89320776c3d2eae4ab5989311b`。
其中只有 Python 标准库和 Node 的 Chat 助手变动。按[验包步骤](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)校验。
Python SDK 同步和异步助手另取同版完整源码，包括读取与写入助手共用的默认头处理。
工具续答包未变。rev794 主备仍须使用唯一完成 ID，缺少历史标识时不能核对整轮。

退回[前一版](../serve-chat-result-parts-20261222/README.md)请在提交
`01d94875c473abf7437d42b4c11844be4069d620` 取源码或验包
`02a4152a79d16803ad2cc419b793d5cf1cf6982e89d960abce25d872066848e9`。
在途操作保留原版、原请求、历史标识和项目。旧版须保持进程环境、SDK 与 HTTP 默认头、传输及前缀不变，
不同项目使用独立配置。历史不符或断线后先确认原服务和完成 ID，不能重发创建。

## L1 结果

以回退提交为基线，复用[已存 Chat 的六条混合消息](../serve-chat-mixed-history-20261212/http.json.gz)和回答。
测试重排分页，注入测试标识、第二页压力拒绝、末页标识冲突和断线。缩页时游标不变，大小从 4 降至 1。
只用本地模拟传输、合成域名与凭据，逐次核对地址、查询条件、所用凭据和默认头。没有请求实网、启动模型或写入设备。

| 入口 | 配对场景 | 基线配置改变 | 修复后完成 | 在发送前停止 | 历史不符 | 断线 |
|---|---:|---:|---:|---:|---:|---:|
| Python 标准库、Node SDK 6.34.0 和 7.47.0 | 100 | 42 | 55 | 15 | 15 | 15 |
| Python SDK 2.8.1、2.33.0、3.42.1 和 3.55.1，同步与异步 | 184 | 112 | 96 | 40 | 24 | 24 |

两组修复后均未越过原配置。第一组对照 [460 次 GET](before.json.gz) 和 [418 次 GET](after.json.gz)，
核对源码与独立解压目录结果相同。第二组对照 [688 次 GET](sdk-before.json.gz) 和 [592 次 GET](sdk-after.json.gz)，
包含普通分页、压力缩页、逐次取密钥、复制时重新读到环境变量，以及改变共享传输的默认头。
首轮普通页把最后两条误拆开，原校验拒绝短页。修正夹具后，普通页断线又触发 SDK 自带重试。
为单独检查首次断线，普通分页用 `max_retries=0`，另两条路径保留调用方的 2 次配置并由助手禁用隐式重试。
普通分页的原有重试设置另有单元检查。应用提供的传输、钩子和动态密钥仍须保证同一租户。

Python 与 Node Chat 分别 160 项，存储与历史合同 45、25 项通过。
另用四版 Python SDK 重放[原有整轮矩阵](../serve-sdk-stored-turn-20261217/README.md)，
272 组、728 次 GET 的结果和查询记录逐条相同，含超时、取消、错误历史与缩页。

合并前的 12 组定向测试通过后，输入语义清单检查发现两个旧摘要。用项目生成器重算，
核对只有两个 Chat 客户端的摘要变化，原语义规则保持不变。独立包内容未变。

## 复核

在完整源码根目录执行第一行可离线核对成对记录。重新采集修复后的结果时，
设置 `ARCHIVE` 为已构建的八文件包路径，`SDK_MAP` 为以 `python-版本` 和 `node-版本` 为键、
解释器和 SDK 包目录为值的 JSON 路径，`SCHEMA_PYTHON` 为含 schema 校验依赖的 Python 路径。
租约输出须选用新目录。

```bash
python3 -IB docs/evidence/serve-chat-history-project-20261222/verify.py
python3 -IB tools/evalscope/gpu_exclusive.py --output .q4t-work/chat-project-check/lease -- \
  python3 -IB docs/evidence/serve-chat-history-project-20261222/verify.py \
  "$ARCHIVE" "$SDK_MAP" "$SCHEMA_PYTHON"
```
