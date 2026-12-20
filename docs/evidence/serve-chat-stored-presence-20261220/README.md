# 已存 Chat 读取时保留原请求的正文存在性

2026-12-20 · [#999](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/999) · A01、A07、A08、A12、Q01 · L1

服务保存合法省略时会在公开页填入 `content: null`。原请求若已丢失一个必填正文，恢复助手不能替它补上。
例如旧式 `function` 结果的 `content` 必须存在，显式 null 可以表示空结果。
普通助手消息只有推理且没有正文时，省略同样不合法。携带实际工具调用、拒答字符串或合法音频引用的助手可省略正文。

取[独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包) `5bad7f73ba83` 或本次主线源码。
Python SDK 同步和异步助手还需仓库的 [python_client.py](../../../tools/serve_chat_storage/python_client.py) 及原有依赖。
回退 [2f7e96524458](../serve-implicit-targets-20261220/README.md) 时，应用需自行在读取前核对原请求是否允许缺少正文。
无证据时保留未决。不得重新提交或执行工具。已登记 rev794 不支持历史标识，组合读取仍需匹配的新服务。

## 证据与边界

* [CPU 探针](probe.json)在当前源码重建，Chat 与预检各复核 826 个[历史输入](../serve-nested-presence-review-20261217/README.md)，判定及错误对象均未变。
  新增 19 类消息，各测省略和显式空值。两个入口都拒绝 10 个无效省略，28 个合法请求进入计划。
  其中 2 个历史音频 ID 在渲染前需私有解析，未验其授权和有效期。
* [新旧包对照](observations.json.gz)使用[真实工具回答](../serve-chat-mixed-history-20261212/http.json.gz)的第一条 JSON。
  根据合法空值消息构造受控页和一致历史标识。只改变调用方保存的原请求。构造页不证明服务能写入非法请求。
  独立 Python、四版 Python SDK 同步和异步、两版 Node SDK 共 11 种方式。
  旧版 418 组均在两次 GET 后交出 `read_release` 调用。新版拦截 110 组，均未发送请求。308 组合法历史仍取回同一工具及参数，原请求未变。
* [既有回归](regressions.json.gz)对照[独立包](../serve-stored-turn-inputs-20261217/README.md) 54 组和
  [Python SDK](../serve-sdk-stored-turn-20261217/README.md) 272 组，分页目标与结果均一致。全部使用内存传输，未运行模型、执行工具或改动服务存储。

## 复核

在本次检出的仓库根目录运行。默认仅读取冻结记录。需要重采时，在本机提供六版 SDK 路径表 `SDK_PATHS`
和已安装项目校验依赖的 Python 解释器 `SCHEMA_PYTHON`。先按手册核对[八个文件及包摘要](readback.json)。
将本版和基线 `fb83b65ad` 的已验独立包路径分别设置为 `CURRENT` 和 `PRIOR`。仅解开通过身份核对的包。

```sh
d=docs/evidence/serve-chat-stored-presence-20261220
python3 -IB "$d/verify.py"
w=$(mktemp -d .q4t-work/turn-input.XXXXXXXX)
mkdir "$w/old" "$w/new"
cp "$PRIOR" "$w/old.tar.gz"
cp "$CURRENT" "$w/new.tar.gz"
tar -xzf "$w/old.tar.gz" -C "$w/old"
tar -xzf "$w/new.tar.gz" -C "$w/new"
python3 -IB tools/serve_protocol/build_probe.py --output "$w/native"
python3 -IB "$d/verify.py" "$w" "$SDK_PATHS" "$SCHEMA_PYTHON"
```

重采写入工作目录的 `observations.json.gz`。旧回归沿用上述两项既有回归目录的 `matrix.py`，另取其输出对照。
