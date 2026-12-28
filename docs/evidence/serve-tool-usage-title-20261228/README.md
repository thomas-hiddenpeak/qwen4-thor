# 项目标题和引用 · 16 文件独立包

[引擎 #1698](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1698) · [核对工具用量](../../SDK_METHOD_COMPATIBILITY.md#恢复时核对工具用量)

从引擎 `9d5e3be0ad0e7197abd926a81b4482778c2ee93c` 生成，只更新 Python 和 Node Responses 读取器。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-turn-client-title-20261228/README.md)一致。
rev798 不生成托管计费用量。缺省保持未知。客户端更新不改变服务端计费或工具执行能力。

```bash
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/effd8b5ff0984d24d55d8385a8597612d0751b17ddb6bc5058d5965db7d3ce9d/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-tool-usage-title-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、客户、版本、键和断点。恢复时沿用签发包。前版能读 `q4t_rc5`，但不会核对 `tool_usage`，
且会在轮询前漏检模型用量。无法确认时暂停工具派发。按以下命令还原并检查原包。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 9deb67b98aad08d8273001b61fdf364021d6ef1d --project-title --build
python3 -IB tools/ci/client_handoff.py --source-commit 9deb67b98aad08d8273001b61fdf364021d6ef1d --project-title --check build/clients/0fe12979c29b7181c53419d5ef2f70218ed7f9e79ef6259f0e52b429d16985fb/q4t-responses-project-title.tar.gz
```

[同版读取器的普通和 beta 验证](../serve-tool-usage-20261228/README.md#原始回放)
