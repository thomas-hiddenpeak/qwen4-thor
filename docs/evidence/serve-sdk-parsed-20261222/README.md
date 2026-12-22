# 用官方 SDK 读取项目登记查询

[#1288](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1288) · A07、A08、A12、Q01 · L1。
基线 `76e5e8a930bf5e97e5e38a9703bdee3b45867973`，沿用[八文件独立包](../serve-cancel-tools-20261222/readback.json) `d9892c68e1e0`。
[客户端用法和版本差异](../../SDK_METHOD_COMPATIBILITY.md#读取结构化项目查询)。没有更换服务、独立包或设备。

## 如何判定

[生成输入](cases.py)从[原始响应](../serve-program-choice-20261216/http.json.gz)核对派发程序、`read_release({})` 调用及其结果、18 个事件和已存回答。
答案 792 来自[当时的登记](../serve-storage-guard-release-20261216/issued.json)。这项历史查询与当前登记版本分开。
原始流保留事件对象和顺序，重编码 SSE。Python 的高层助手使用 SDK 生成的等价整数格式，并按实际发出的格式投影快照。
其他 28 例均为派生输入。包含过程消息、拒答、失败、截断、断线、错误调用 ID、替换工具结果以及字符串、精度和重复属性反例。

[Python](read.py) 和 [Node](read.mjs) 先验原工具调用和待提交的回填，再读取原生 SDK 资源或事件。
各模式为独立的进程内传输，逐个核对一次 POST。没有网络请求、模型启动、真实工具执行或写入重试。
仅在已存流缺尾且显式设置回调时，允许按同一 ID 读一次 GET。读取中抛错时保留游标，未启动 GET。
`confirm` 针对这个单程序任务只接收一份已完成的程序结果及之后的助手消息。核对原调用 ID、登记值和最终答案。
应用掌握原始授权及实际结果。通用读取器处理完整继承历史时的父 ID 问题见 [#1290](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1290)。

## 回放结果

每个客户端入口包括 16 例四种读取方式、5 例两种流式读取方式、8 例底层流式恢复。
Python 四版各测同步和异步，Node 两版各测一次，共 820 组。70 次 GET 中 10 次得到可用结果，50 次发现协议冲突，10 次由应用拒绝额外回执。
10 次传输抛错均未交付。只有原查询、两种正常的过程消息和相符的 GET 可交付，合计 121 组。
其余 699 组含 9 组旧 SDK 在普通进度文本上解析失败，保留异常。相同输入经显式格式和普通创建入口均可读。
没有用另一次 POST 补救失败。Python 2 系列的高层路径有序列化警告，逐例保留出现标志。

[观察值](observations.json.gz)逐项保存助手的状态与解析值或异常名、应用结论、游标终态、最后已确认序号、警告标志、GET 次数。
未调用助手时首项为空。流式助手只在事件终态通过核对后读取。
终态提交 236 次，含失败、截断和应用拒绝的结果。游标只表示协议进度。GET 成功也不合成终态事件。
Python 3 的首次断线试跑捕获范围漏掉 SDK 包装的 `APIConnectionError`。复验同时核对注入的底层读错误和外层类型。

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1291#pullrequestreview-6453421464)发现旧示例只数程序结果。
在正确程序结果之后添加另一笔陌生函数回执 700，或在查回时才出现该回执。
[原示例的 50 组结果](before.json.gz)全部错误交付。收紧输出范围后全部拦截。
创建和查回都禁用重试和跳转，Node 在传输中断言跳转选项。实际重定向的影响参见[单次写入](../serve-sdk-single-write-20261218/README.md)。

## 复核

在该提交根目录运行。离线复核只用 Python 标准库。

```sh
d=docs/evidence/serve-sdk-parsed-20261222
python3 -IB "$d/verify.py"
```

重新采集需设置 `SDK_MAP` 指向六个 SDK 环境的 JSON 映射。键见[采集入口](collect.py)，Python 值为解释器路径，Node 值为 openai 包目录。采集用 Node 24.18.0。
先核对原包哈希，再在独立临时目录解包。操作仅用已安装的 SDK 和合成传输。

```sh
set -eu
d=docs/evidence/serve-sdk-parsed-20261222
sha=d9892c68e1e0bccdfd7bc0e7025f8913b25aa2aa31775495302dd7e2e32aaafd
archive="build/clients/$sha/q4t-chat-responses-handoff.tar.gz"
printf '%s  %s\n' "$sha" "$archive" | sha256sum -c -
mkdir -p .q4t-work
scratch=$(mktemp -d .q4t-work/parsed.XXXXXX)
cp "$archive" "$scratch/"
tar -xzf "$scratch/q4t-chat-responses-handoff.tar.gz" -C "$scratch"
python3 -IB "$d/collect.py" "$SDK_MAP" "$scratch" "$scratch/replayed.json.gz"
python3 -IB "$d/verify.py" "$scratch/replayed.json.gz"
```

复核首审反例时，使用本版 `cases.py` 只保留 `extra-receipt` 和 `extra-recovered` 两例，按 `collect.py` 的子进程参数运行提交 `ba3db57959e36e87acf79da7a6b9a9e9a8d2cb63` 中的 `read.py` 和 `read.mjs`。离线复核逐个对照新旧结论。

回退时保留已验包、原始请求、响应 ID、最后已确认的位置和工具账本。暂停自动交付，按原租户查回再人工核账。
