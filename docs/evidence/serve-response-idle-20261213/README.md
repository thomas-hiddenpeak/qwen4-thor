# 长工具调用期间的 SSE 心跳

在 rev776 上，程序化 Python 读取并写回一个 6 秒的 MP4。原客户端在 120 秒内没有收到下一段数据，断连时服务已生成 127 个 token。把客户端等待加长，同一业务在 139 秒完成，原始公开流里有 41 个事件、零个心跳。两次运行均保留。 [原始超时和客户端](../serve-program-video-artifact-20261213/first-attempt.tar.gz) · [较长等待的实际流](../serve-program-video-artifact-20261213/http.json.gz)

缓冲中的工具参数可能暂时没有可公开的内容。HTTP 写入器在一次写入零字节后仍会更新时间，心跳线程因此推迟发送。处于终态时，这种写入还会错误地允许结束 HTTP 分块。修复后，只有实际发送的数据才更新最近写入时间和终态标志。两个定向反例在修复前均失败，修复后 16 项会话合同和 25 项 HTTP 响应合同全部通过。 [首次回归](before.log) · [会话合同](after.log) · [HTTP 合同](http-response.log)

Thor 使用原始 120 秒客户端、已登记配置和原生 TLS，在隔离状态中启动候选程序。139 秒的响应带有 27 个 SSE 心跳。客户仍收到 41 个有序业务事件，按同一响应 ID 重读得到完全相同的 41 个事件。两次下载均与 1,888 字节对照完全相同，另一租户访问已有或不存在的文件均得到 404。一次模型启动、9 个公开 HTTPS 请求，独占租约约 172 秒。服务正常退出，端口全部释放，13 份设备状态逐项一致。 [客户回包](http.json.gz) · [业务与清理](result.json) · [设备租约](lease.json)

在项目根目录执行 `python3 -IB docs/evidence/serve-response-idle-20261213/verify.py` 可离线复核。实机驱动使用前例首次归档里的 `client.py` 作为同目录的 `business.py`，并校验候选的引擎和协议摘要。1,151 个协议源码输入中只有 HTTP 写入器变化。设备默认仍是 rev776，需要短读取超时支持的预构建部署在下一次综合发行纳入候选。 [源码与程序身份](native.json) · [设备驱动](device.py) · [rev776 交接](../serve-integrated-recovery-release-20261213/issued.json)
