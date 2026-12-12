# 从 GitHub 查询 rev770 的真实发行记录

Thor 在已登记的 rev770 主包上启动隔离的服务实例。授权客户通过原生 TLS 提交 Responses 请求，程序工具调用托管 shell，从 GitHub 的公开 Git API 读取本项目发行提交。模型返回的源码树为 `e338b351dcbd24c047f612f5c43a11f33c3d6d60`。提示只给出了提交地址。离线验证器从本地规范 Git 对象独立重算提交 ID，并逐项比对源码树、两个父提交和发行说明。 [发行提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/29b9ccf67dbaf6e25ea435025b9aaee59917a90f) · [Git 对象](release-commit.raw.gz) · [回执](result.json)

| 客户操作 | 实测结果 |
|---|---|
| 查询及下载 | 工具输出与容器下载的 2,873 字节完全相同，同一响应 ID 读回原答案。成功读取使用供应商公开权限 |
| 租户隔离 | 无该端点授权的客户请求执行得到 403。读取另一客户的响应和文件均得到 404 |
| 上游拒绝 | GitHub 独立探针对故意无效的凭据返回 401。携带同一测试值的托管 shell 调用得到 502 和 `shell_resource_failed`，回复未包含供应商的错误正文 |
| 失败后的服务 | 命令在读取前写入的临时文件未提交。同一模型随后回答另一条 Chat 得到 42，readiness 为 200 |
| 清理 | 删除响应和两个容器后按原 ID 查询均为 404。模型正常退出，端口释放，登记保持 STOPPED，13 份受保护文件摘要与运行前一致 |

首次仅允许公网的策略得到 502。本机 DNS 将 `api.github.com` 解析到保留地址 `198.18.0.23`。在原生读取器上单独对照，公网策略、仅允许本机已核实出口的策略、该出口携带无效凭据分别得到 502、200、502。后两者均使用指定域名、单个 IPv4 地址、443 端口和系统 CA。该策略只传给隔离实例，设备发行配置保持原有设置。 [首次业务原件](public-only-http.json.gz) · [读取器对照](reader.json) · [实测策略](provider-policy.json)

定向复验完成 18 个客户请求，租约 154.857 秒。计入首次的 3 个请求和 139.629 秒，本次共启动模型 2 次，21 个请求，租约合计 4 分 54 秒。 [两次计时](timing.json) · [成功租约](lease.json) · [首次租约](public-only-lease.json) · [上游响应](origin.json)

四版 Python 和两版 Node SDK 使用本次原始 JSON 和 HTTP 状态离线回放，每版各读取一次保存的答案，以及 403、404、502 三种异常。六版均保留项目错误码。回放关闭自动重试，未额外调用模型。私有供应商的真实授权成功、账号权限和分页仍需对应账号及稳定记录。 [客户端结果](clients.json) · [客户原始回包](http.json.gz)

可在仓库根目录独立复核。

```sh
python3 -IB docs/evidence/serve-public-project-provider-20261213/verify.py
```
