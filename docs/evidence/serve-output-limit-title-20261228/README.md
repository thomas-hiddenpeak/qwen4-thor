# 项目标题和引用 · 16 文件独立包

[引擎 #1702](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1702) · [核对输出上限](../../SDK_METHOD_COMPATIBILITY.md#恢复时核对实际输出上限)

从引擎 `d1b94bfe4bb7c70f61c848cc6a1afadb4a1fed22` 生成，只更新 Python 和 Node Responses 读取器。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-tool-usage-title-20261228/README.md)一致。
服务在受理时决定实际输出上限。此客户端改动不改变模型预算、服务运行或设备登记。

```bash
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/6bf8a04eaa5eb9c77f7ff8210db622fd71e9ff1a6f0b347ce08258b936562938/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-output-limit-title-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、调用身份、版本、键和断点。原任务继续使用签发包。旧包不能打开 `q4t_rc6`，且原请求省略上限或传 `null` 时，
不能确认断线前后实际输出上限一致。先核对原始回执，发现冲突时停止派发，保留最后可信位置。还原旧包如下。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 1ca0f4993bab09655f22af8c400b51e68057d3b8 --project-title --build
python3 -IB tools/ci/client_handoff.py --source-commit 1ca0f4993bab09655f22af8c400b51e68057d3b8 --project-title --check build/clients/5902bd3415fe07a41623e883bf1ff4d42c0afe3ad28f544e083f19ef47c9b250/q4t-responses-project-title.tar.gz
```

[同版读取器的普通和 beta 验证](../serve-output-limit-20261228/README.md#原始回放)
