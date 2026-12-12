# 从程序化 Python 回答下载生成的文件

Thor 在已登记的 rev770 主包上单独启动一次服务，使用私有客户状态和原生 TLS。客户端上传该版真实登记回执，Python 在隔离容器内写出 `release.txt`，模型按严格 JSON 返回发行号和下载引用。85 字节的文件包含原件中的发行号和完整主包 SHA-256。验证器独立从登记回执构造预期字节。 [登记原件](../serve-python-runtime-release-20261212/issued.json) · [业务结果](result.json)

| 检查 | 实测 |
|---|---|
| JSON、实时 SSE、持久 SSE | 三者包含同一文件引用。39 帧按序读回，引用位置准确覆盖答案中的下载地址 |
| 文件公开接口 | 使用回答给出的容器和文件 ID 取得元数据和原件内容，85 字节逐字节相等 |
| 其他租户 | 读取真实文件与读取不存在的文件均为 404，错误码相同 |
| 设备与恢复状态 | 8 个公开 HTTPS 请求，1 次模型生成，租约 145.7 秒。进程正常退出，端口释放，13 份状态摘要一致 |

这项 L2 验证使用当前已签封的主包。源码、两个发行包和设备登记均直接复用。六版 SDK 的文件列表与下载合同已在本组发行中用原始回包复核。 [原始回包](http.json.gz) · [租约](lease.json) · [六版客户端](../serve-python-runtime-release-20261212/registration/file-sdk.json)

离线核对业务、监控样本和租约可在仓库根目录执行。

```sh
python3 -IB docs/evidence/serve-program-file-citation-20261213/verify.py
```
