# Responses 恢复中的首次 401

[#962](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/962) · L1 · [使用与核验](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)

独立客户端 `c0d51522cae459e86db803e4ca91425e12659b232e7024cfb680f04c62281bfb` 交还首次 401。
回退到 [`c4c7f2924e38c335bcd7e3344d2b1965b018ffd1305f067cdc0ddbab13464038`](../serve-appended-discovery-20261220/README.md)
后，使用静态 API Key 避免工作负载身份重发。不要直接重试原操作。
[两包清单](readback.json)各八文件。只有 Responses 的 Python 和 Node 读取器改变。
rev794 和单独分发的[单次写入助手](../serve-cancellation-readback-20261220/README.md)保持原样。

## 复现和边界

SDK 工作负载身份遇到 401 后可在普通重试次数为零时再次发送，两个请求的重试头均为零。
[Python](identity.py) 的同步与异步入口使用模拟身份交换及内存传输。
[Node](identity.mjs) 的身份和业务请求均由内存处理。各响应带有尝试序号，以确认返回哪一次错误。
只在 Python 临时客户端和 Node 本次请求中消耗 SDK 独立的刷新重发次数。使用了 SDK 内部接口，
升级后需要复验。测试不连接真实认证系统，也不提供服务端幂等或任意自定义传输的保证。

[新旧包对照](observed.json.gz)覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 及 Node 6.34.0、7.47.0。
两种路由各测五个入口，分别是 JSON 和流式创建查回、按 ID 读取、从序号 0 续读与后台取消。
beta 同时带多代理头。另两项核对会话追加带投影和已存 Chat 元数据的原键查回。
检查目标、正文、选择器、操作键和实际发送次数。

- Python 2.8.1 无工作负载身份。其余五版共八个入口，96 组从两次发送减少到一次。
- 所有版本共十个入口，120 组静态 API Key 对照保持一次。
- 18 组直接调用原客户端的 GET 行为保持不变，含八组仍会在 401 后重发的对照。
- 另在新源码和同版三文件助手上复跑[先前的 420 组 SDK 观测](../serve-sdk-beta-recovery-20261219/README.md)，
  静态密钥下请求和结果逐项相同。包含 beta 选择、断点、终态和失败对照。

## 核验

运行 `python3 -IB docs/evidence/serve-recovery-identity-20261220/verify.py` 核对归档。
复跑时按[版本配置](../serve-discovery-interruptions-20261220/README.md#对照和复核)提供
`--sdk` 与 `--directory`，后者应含对应八文件解压目录 `old` 和 `new`。
在此版源码运行历史对照或用 `--source` 指向含同版读写器的仓库根目录。
[证据清单](change-validation.json)登记输入和产物。未启动模型或更换在机版本。
