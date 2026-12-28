# 工具续答 · 10 文件独立包

[引擎 #1704](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1704) · [轮询接续](../../SDK_METHOD_COMPATIBILITY.md#从后台轮询恢复同一条响应)

从引擎 `4df7ce5379d49a432e467e6f238040322516b411` 生成，更新 Python、Node 读取器和 TypeScript 声明。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-output-limit-followup-20261228/README.md)一致。
客户端验证来自相同响应的回执，不改变服务的调度、生成和设备登记。

```bash
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/3cda0a3765ff6f4994fc9b16ef0c1fe471b51fd76220a3931f50cacc0fe80430/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-poll-recovery-followup-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、调用身份、版本、键和断点。原任务继续使用签发包。前版可以继续使用 `q4t_rc6`，但无法打开 `q4t_rp1`。只存响应 ID 时，
不能确认先后两次读取的模型、创建时间和实际输出上限一致。先核对原始回执，发现冲突时停止派发，保留最后可信位置。还原旧包如下。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 56ecf74788a3da1cd5ff6ae52de1b1a3be3aece4 --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 56ecf74788a3da1cd5ff6ae52de1b1a3be3aece4 --tool-followup --check build/clients/e012aa29bad799159dbff2060588c221c7a34b16063e99f4540c2cec57124062/q4t-responses-tool-followup.tar.gz
```

[同版读取器的普通和 beta 验证](../serve-poll-recovery-20261228/README.md#原始回放)
