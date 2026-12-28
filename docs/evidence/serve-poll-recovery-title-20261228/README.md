# 项目标题和引用 · 16 文件独立包

[引擎 #1704](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1704) · [轮询接续](../../SDK_METHOD_COMPATIBILITY.md#从后台轮询恢复同一条响应)

从引擎 `e24a95d40a8565ba53859912cfd67b11a4b3048d` 生成，更新 Python、Node 读取器和 TypeScript 声明。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-output-limit-title-20261228/README.md)一致。
客户端验证来自相同响应的回执，不改变服务的调度、生成和设备登记。

```bash
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/7c57a618775ef8577881721b7025804caf00de13b632f0a26c5c2d6209b6a897/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-poll-recovery-title-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、调用身份、版本、键和断点。原任务继续使用签发包。前版可以继续使用 `q4t_rc6`，但无法打开 `q4t_rp1`。只存响应 ID 时，
不能确认先后两次读取的模型、创建时间和实际输出上限一致。先核对原始回执，发现冲突时停止派发，保留最后可信位置。还原旧包如下。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 56ecf74788a3da1cd5ff6ae52de1b1a3be3aece4 --project-title --build
python3 -IB tools/ci/client_handoff.py --source-commit 56ecf74788a3da1cd5ff6ae52de1b1a3be3aece4 --project-title --check build/clients/8f9a97660fc9ca7a9e1fe39c61e5f17867dbf404dda32b77a9e41582e89a93ae/q4t-responses-project-title.tar.gz
```

[同版读取器的普通和 beta 验证](../serve-poll-recovery-20261228/README.md#原始回放)
