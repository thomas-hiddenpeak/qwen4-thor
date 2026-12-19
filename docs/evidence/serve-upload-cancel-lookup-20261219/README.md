# 取消 Upload 后按创建键查回

[#870](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/870) · [应用操作与回退](../../SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果) · [原生构建](../serve-file-recovery-20261217/README.md)

2026-12-19，Thor L2，验证上传存储与 TLS 传输。使用主线 `b84211127` 的单次写入助手，
复用[已核验的构建](../serve-file-recovery-20261217/build.json.gz)中的原生 Files 进程
`dfc89ca75128` 和入口 `51ff2a59f760`。两者均逐字节核实。Files 是链接该批 C++ 服务库的测试进程，
读写真正的私有对象库。准入决策由[测试进程](../../../tools/serve_responses/test_files_transport.py)提供。
未启动模型，未测试完整托管接管、其他构建或跨包回退。rev794 两包均无此创建回执。

## 结果和原始记录

[六版实测](observation.json.gz)使用 Python 2.8.1、2.33.0、3.42.1、3.55.1 同步调用和
Node 6.34.0、7.47.0。原 SDK 允许两次重试，每次操作使用新的单次写入副本。

1. 各创建一份三字节 Upload 并写入一片。取消收到 200 头后，传输钩子直接关闭响应体并报告断线。
   未读取取消正文，没有再次发送取消。六次带原创建键和原 JSON 的只查都返回原 ID 及 `cancelled`。
2. 先正常关闭入口与存储，再用已关闭对象目录的副本启动另一对私有进程。六个 SDK 再查仍为同一结果。
   六个分片查回都收到 `409 upload_not_pending`，两次 File 列表均为空。
3. 另用相同创建键换租户，以及原租户用不存在的键各查询一次，均为 `409 stored_write_outcome_unknown`。
   总计 36 条 SDK 请求，另有这两次拒绝、两次就绪和两次文件列表读取。两个存储进程、两个入口退出码均为 0。
   13 份受保护记录未变。成功[租约](lease.json)约 8.27 秒，10 次采样未发现 GPU 进程，不能排除采样间隔内的干扰。

[首次失败](first.json.gz)保留首版驱动摘要、失败租约、断言和 Python 2.8.1 的四条请求。
原断言假设授权次数等于 HTTP 请求数，忽略了[接入、转发前和分片结束时的检查](../../../src/service/ingress_main.cpp)。
仅改驱动，按请求和授权通道分别计数。首次约 2.17 秒，未用作通过证据。
归档去除本机目录和锁路径。操作键均为专用测试数据。

## 离线核对

```sh
python3 -IB docs/evidence/serve-upload-cancel-lookup-20261219/verify.py
```

复核两轮 ID、请求、控制通道、拒绝、租约、清理及 14 个反例。保留[Python 调用](python_client.py)、
[Node 调用](node_client.mjs)与[实测驱动](driver.py)。无需为离线核对重启服务。
实机复跑需同摘要二进制、六个本地 SDK、新输出目录与完整独占租约。
使用 `.q4t-work/serve-upload-cancel-lookup-20261219/` 存放 `host`、`ingress` 和
`sdk-paths.json`。后者按 `python-3.55.1` 等版本名映射到对应解释器或 Node 包目录。
已登记的构建目录仅用于只读核对。
