# 工具续答 · 10 文件独立包

[引擎 #1698](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1698) · [核对工具用量](../../SDK_METHOD_COMPATIBILITY.md#恢复时核对工具用量)

从引擎 `9d5e3be0ad0e7197abd926a81b4482778c2ee93c` 生成，只更新 Python 和 Node Responses 读取器。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-turn-client-followup-20261228/README.md)一致。
rev798 不生成托管计费用量。缺省保持未知。客户端更新不改变服务端计费或工具执行能力。

```bash
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/a8258b5d5ed46241ee1f685435a55fe3f8b9d92ac4bba556bd8cd8b42bbd2e6f/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-tool-usage-followup-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、客户、版本、键和断点。恢复时沿用签发包。前版能读 `q4t_rc5`，但不会核对 `tool_usage`，
且会在轮询前漏检模型用量。无法确认时暂停工具派发。按以下命令还原并检查原包。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 9deb67b98aad08d8273001b61fdf364021d6ef1d --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 9deb67b98aad08d8273001b61fdf364021d6ef1d --tool-followup --check build/clients/a70f85c7ff8a7f2c60181e295af76322391771bd9f9cc07d3e37ae9267d2adbf/q4t-responses-tool-followup.tar.gz
```

[同版读取器的普通和 beta 验证](../serve-tool-usage-20261228/README.md#原始回放)
