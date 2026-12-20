# 跨客户端恢复项目发行号查询

2026-12-20 · [#1007](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1007) · A07、A08、A12、Q01 · L2

## 交付和回退

[使用说明](../../APPLICATION_SERVICE.md#客户端与恢复边界)与[实测交接表](../../SDK_METHOD_COMPATIBILITY.md)适用于完整源码。
[Python](../../../tools/examples/response_project_receipt.py) 与 [Node](../../../tools/examples/js/response_project_receipt.mjs)
各自通过 OpenAI SDK 发起请求。Node 用短时 Python 3 子进程处理本地记录与响应校验，不需要常驻服务。
使用可信的 Python 运行环境、同一账号、静态密钥和原始绝对路径。不要把工作目录或密钥公开。
独立读取器 [547eb39869f8](../serve-response-action-refusal-20261220/README.md) 中没有应用示例。
服务端和独立包均未改动。回退保留原操作目录和已选格式，用配套的[同步 Python](../serve-project-typed-20261220/README.md) 接手。

## Thor 记录

rev794 私有主包启动一次，使用两个依次启动的原生 TLS 入口。同一地址和证书。
普通查询在创建回执到达后结束 Python 进程，Node 按键查回并发起回答，收到首帧后取消本地等待。
beta 查询在 Node 收到创建回执头后丢弃正文，异步 Python 按键查回，首帧和 ID 落盘后退出。
两条均更换入口后按 ID 查询，跨客户端复核发行号 794、调用 ID、引用与摘要。再次重开仅使用本地凭据。
两次首轮查回都已经完成。进行中状态另有离线覆盖。

[观察记录](observation.json.gz)包含能力读取一次和两组各四次请求。用 inotify 独立观测
[固定资料](../serve-combined-delivery-20261217/issued.json#L4-L6)的打开和关闭，每组只出现一对。
四轮生成共结算 1,226 token，另一租户无准入和扣费。退出时无在途请求、预留或分配残留。
13 份受保护文件未变，端口可重新绑定。[独占租约](lease.json)用时约 52.8 秒。
未观察到其他计算进程，采样间隔内的短时干扰不能排除。本轮未重启模型，未执行发行或长稳。

## 身份预检修订

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1008#pullrequestreview-6429074519)发现
默认项目请求头可能覆盖 SDK 属性，动态密钥回调也可能在提交时换身份。
原实机记录对应 `dffccf7c9`，当时使用静态密钥和无冲突的默认头。保留[原件和修订版的摘要与差异](client-identities.json)。
复核程序逐处撤销客户端预检的变化后比对实机源码摘要，资料工具、操作目录格式和恢复逻辑沿用原验收。
修订后六版 SDK 通过 366 项身份冲突检查。新建、丢失回执后恢复和本地读取均未向错误身份发请求或交出凭据。
本次修订仅复验 L1 客户端行为，未再次启动模型。

## 本地复核

```bash
python3 -IB tools/ci/selected_unit.py tools/examples/test_response_project_receipt.py
node --test --test-reporter=tap tools/examples/js/test_response_project_receipt.mjs
python3 -IB docs/evidence/serve-project-async-20261220/verify.py
```

[本地合同](contracts.json.gz)覆盖四版 AsyncOpenAI 各 6 组及两版 Node 各 8 组。
Node 默认测试使用本地传输夹具。指定 `Q4T_LOOKUP_SDK_DIR`、`Q4T_LOOKUP_SDK_VERSION`
可换成对应 SDK 的内存传输，版本为 6.34.0 或 7.47.0。
Python 覆盖单写锁、等待 JSON、工具读取中多次取消和流中断后接管。
核验程序另拒绝 12 项被改动的记录，包括工具绑定、入口、进度和结算。

复现实机时参考[环境与独占命令](../serve-project-beta-20261220/README.md)。
在根目录下用新建的 `.q4t-work` 子目录保存 `client_handoff.py --check` 的 `client.json`。
用 `prepare.py 工作目录 独立包文件` 复核八个文件并准备驱动。SDK 环境表还要提供
`node-6.34.0` 和 `node-7.47.0` 的安装目录。把四版解释器执行工作目录 `matrix.py` 的输出存成
`python-版本.json`，四版 `identity.py` 的输出存成 `identity-版本.json`，两个 Node 版本的 TAP 存成
`node-版本.tap`。用同一把 GPU 租约运行工作目录
`driver.py`，上限 1 次模型启动、20 个业务请求、10 分钟。用 `collect.py 工作目录` 提取到新的
`collected/`。保留原始结果并另查密钥脱敏、设备身份和未变的交付渠道。
