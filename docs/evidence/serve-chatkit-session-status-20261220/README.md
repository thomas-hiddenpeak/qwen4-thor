# ChatKit 取消后核对原会话

[#1061](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1061) 为 A08、A12 增加 q4t 只读扩展。
[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对-chatkit-会话状态)含 Python、Node 入口和失败处置。
L2 验收对象为源码，部署仍用 rev794。[登记主备的路径](installed.json)均未声明状态查询。
需要新能力时，同时升级引擎、入口和[写入助手](helpers.json)，下次综合发行按 Q02 复核主备、升级及回退。
退回 `4be9502ba` 后保留未决操作，不重发取消。不改变存储格式、Chat 和 Responses 八文件包或参考方法数。

## 验收边界

- [引擎](native.json.gz)对照[前一候选](../serve-chat-media-fields-20261220/native.json.gz)，
  [1,157 个来源](sources.json.gz)中变更 4 个。复用原依赖，重编 385 个对象并重链。
  [原生入口](ingress.json.gz)按生产参数重编 22 个对象。未替换设备程序。
- [6 项原生检查](units.txt)覆盖重开存储、相同租户、错误方法、查询和正文、私密字段损坏时不解密、
  错误状态、到期和取消。重复查询前后比对完整记录与修订。
  首次测试链接遗漏 WebP 测试入口，补入现有测试源码后生成[测试程序](units-link.json)。
- [Thor](thor.json) 使用 [隔离驱动](device.py) 和临时凭据，1 次模型启动、1 个 TLS 入口。
  [真实 SDK 传输](loss.py)对一次已成功的取消丢弃回包，Python 3.55.1 收到连接错误。
  随后通用 GET 得到 `cancelled`。另一会话自然到期，原会话仍已取消。两个客户共 16 次请求，
  包含缺选择器、错误凭据、跨租户和无效查询。未执行生成、主轻切换或模型重启。
  回执只保存测试对象标识、状态投影和已核对的环境信息。会话密钥未写入回执。
- [独占租约](lease.json)约 49 秒。[46 次采样](monitor.json.gz)没有观察到竞争，不能排除短于采样间隔的干扰。
  模型正常退出，端口释放，受保护的 13 个文件未变，CUDA 分配记账归零。此记账不覆盖整机物理内存。
  租约中的绝对路径已改为相对路径和部署根占位符。租约及子进程成功。
  外层登录 shell 显式退出时返回 1，空命令也能复现，跟踪到退出时的 `clear_console -q`。
- [六版 SDK 回放](observed.json.gz)对照实机投影，包含四版 Python 的同步、异步和两版 Node。
  每种 37 项，共 50 次状态读取、120 次发送前拒绝、140 次回包拒绝及 60 次错误或断线。
  逐项核对方法、路径、无请求正文、选择器和发送次数。307 未跟随，401、404、429、503 和断线未重发。
  回放使用内存传输。当前状态不能证明操作归属，未做 24 小时保留期实跑。
- 单元与合同检查通过 43 项 Python、28 项 Node 和 1 项 OpenAPI 鉴权检查。
  [类型样例](types.mts)在两版 Node SDK 下按严格模式编译。入口清单核对 249 条业务路由、412 条原生路由和 41 个变异。
  可选前置核对生成配置，实机流量走原生入口。

## 复核

在此提交的完整源码根目录运行。第一组只读回执和源码。第二组需要本机六版 SDK 环境索引，
其中 Python 值指向解释器，Node 值指向包目录。Python 3.11 及以上，Node 22 及以上。

```bash
d=docs/evidence/serve-chatkit-session-status-20261220
python3 -IB "$d/verify.py"
python3 -IB "$d/readers.py" --sdk "$SDK_ENVIRONMENTS"
```

[双包核对](installed.py)接受含 `primary/bundle` 与 `fallback/bundle` 的目录，按登记清单逐层核对引擎和 OpenAPI。
[短验](business.py)只适用于为此阶段准备的工作目录，驱动读取登记版本和候选摘要，要求独占锁已继承。
原现场保留在私有工作目录。复核历史记录无需启动设备服务。
