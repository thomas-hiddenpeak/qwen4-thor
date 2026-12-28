# 项目标题和引用 · 16 文件独立包

[引擎 #1696](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1696) · [核对省略回执](../../SDK_METHOD_COMPATIBILITY.md#核对跨轮省略的推理条目)

从引擎 `d62481986ce32705bb8c59574bc9d3893bf1d7a7` 生成，只更新 Python 和 Node Responses 读取器。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-background-client-title-20261228/README.md)一致。
rev798 尚不产生省略回执。仅客户端升级不会改变服务能力。

```bash
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/3eb41d71614852e2d7218891b77a7662267759d151c99f8beca3c7558230eb4e/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-turn-client-title-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、客户、版本、键和断点。恢复时沿用签发包。前版不能校验省略记录，也无法读取 `q4t_rc5`，
使用前核对原件。无法确认时暂停工具派发。按以下命令还原并检查原包。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 2edaab97ea224e17c78c1ce0f4b66893dec436c5 --project-title --build
python3 -IB tools/ci/client_handoff.py --source-commit 2edaab97ea224e17c78c1ce0f4b66893dec436c5 --project-title --check build/clients/d981b5277705702dc0daa70b1f879c68c77c2a75feeb21f9a01d1c521f75fe53/q4t-responses-project-title.tar.gz
```

[同版读取器的普通和 beta 验证](../serve-turn-client-20261228/README.md#原始回放)
