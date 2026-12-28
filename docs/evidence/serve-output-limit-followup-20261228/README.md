# 工具续答 · 10 文件独立包

[引擎 #1702](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1702) · [核对输出上限](../../SDK_METHOD_COMPATIBILITY.md#恢复时核对实际输出上限)

从引擎 `c9cd8f7e0ea79fc1b671fd4b64a1e13b4aa8bd92` 生成，只更新 Python 和 Node Responses 读取器。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-tool-usage-followup-20261228/README.md)一致。
服务在受理时决定实际输出上限。此客户端改动不改变模型预算、服务运行或设备登记。

```bash
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/e012aa29bad799159dbff2060588c221c7a34b16063e99f4540c2cec57124062/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-output-limit-followup-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、调用身份、版本、键和断点。原任务继续使用签发包。旧包不能打开 `q4t_rc6`，且原请求省略上限或传 `null` 时，
不能确认断线前后实际输出上限一致。先核对原始回执，发现冲突时停止派发，保留最后可信位置。还原旧包如下。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 1ca0f4993bab09655f22af8c400b51e68057d3b8 --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 1ca0f4993bab09655f22af8c400b51e68057d3b8 --tool-followup --check build/clients/7a3b25b91f2337fbbc82bcad1a8552ba8717d9bb62b6c5ade31a10ed9c02b5a2/q4t-responses-tool-followup.tar.gz
```

[同版读取器的普通和 beta 验证](../serve-output-limit-20261228/README.md#原始回放)
