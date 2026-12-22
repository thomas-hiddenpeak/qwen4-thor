# 只开启 Responses 流式时的单次写入与恢复

[#1310](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1310) · A07、A12、Q02 · L2 主机隔离包 · [使用和回退](../../SERVE_ACCESS.md#核对随包的-responses-客户端)

旧打包器在 `responses.stream=true`、压缩关闭时只交付终态读取器。验包成功，Python 和 Node 却找不到
`write_client`。同一夹具打开压缩后可以加载两端助手。新制仅流式包在
`response_terminal_sdk_readers_version=2` 下绑定读取器和写入助手各三件。程序工具仍按自身开关选择。
启用压缩时继续由压缩清单登记写入模块，终态清单不重复登记。没有改变引擎能力。

## 核验范围

[打包驱动](device.py)在 [Thor](device.json) 上分别以基线 `92db0d138` 与修改后的源码为工作目录，沿用
`PackageTests` 的元数据夹具。首次打包后从包内源码重封装，再用各自随包命令和项目核验入口逐个比对实际客户端文件。
夹具二进制未执行。整个对照持同一租约。驱动在工作目录的 `.q4t-work/` 留原始结果，临时包退出时清理。

* [基线](old.json.gz)每份三件，四版 Python 和两版 Node 在首次包与重封包的 12 次加载都因缺写入模块停止。
* [当前](new.json.gz)每份六件。[Python 同步与异步](clients.py)使用 2.8.1、2.33.0、3.42.1、3.55.1，
  [Node](clients.mjs)使用 6.34.0、7.47.0。两次均从各自客户端目录导入。
  普通和 beta 各覆盖后台 JSON 与 SSE。以[真实记录](../serve-responses-creation-receipt-20261217/observation.json.gz)
  在进程内模拟丢失首个回包。每份包 40 组。原客户端的重试上限为 2，每组恰好两次 POST，
  第一次创建，第二次同键只查。路径和原始请求内容一致，只增加 `q4t_replay_only=true`。
  两次重试计数均为零，查回原 ID、完成状态及答案 42。首次与重封结果一致。
* [25 项打包测试](units.txt)含程序工具、旧终态清单、无客户端、压缩、混合、缺件、损坏与错误版本。
  客户端文件失效时仍可单独核对引擎。[初次清单检查](inventory-first.txt)只报告打包器摘要变化。
  核对清单选择、重封装和核验分支后更新此项，[41 项变异检查](inventory.json)通过。

```sh
python3 -IB docs/evidence/serve-stream-write-package-20261222/verify.py
```

交付渠道为主线打包工具，未改变 rev794、独立包或在途任务。旧版只分发实际登记的文件，回退前保留能核验新清单的同版命令。
需要随包使用时，下一次综合发行用实际签封主备包分别核验。此处未启动模型、网络服务或整机恢复试验。
