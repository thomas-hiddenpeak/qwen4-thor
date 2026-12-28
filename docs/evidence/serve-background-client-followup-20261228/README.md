# 工具续答 · 10 文件独立包

[引擎 #1692](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1692) · [核对原请求](../../SDK_METHOD_COMPATIBILITY.md#responses-后台窗口与原键查回)

从引擎 `6b9f7a6d1c47cdc824dd8bec68d2edfc9530267c` 生成，只更新 Python 和 Node Responses 读取器。
[逐文件记录](readback.json)保留前后摘要和交叉拒绝。每包在六版 SDK 上的
[1,440 组项目查询](project.json.gz)与[前版](../serve-client-dependencies-followup-20261228/README.md)一致。
rev798 仍不支持提交后台窗口。客户端检查不改变服务能力。

```bash
python3 -IB tools/ci/client_handoff.py --tool-followup --build
python3 -IB tools/ci/client_handoff.py --tool-followup --check build/clients/c8fe304e7ef83e88fec3e54d5e10d0eaf2edb796cec5fb46a1397668e5df5bc4/q4t-responses-tool-followup.tar.gz
python3 -IB docs/evidence/serve-background-client-followup-20261228/verify.py
```

## 在途操作与回退

保留原始 JSON、客户、版本、键和断点。恢复时沿用签发包。前版不会拒绝所有非法后台选项，
使用前核对原件。无法确认时暂停工具派发。按以下命令还原并检查原包。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 26d69426bab95f0e3f64f536f09274df7ab43917 --tool-followup --build
python3 -IB tools/ci/client_handoff.py --source-commit 26d69426bab95f0e3f64f536f09274df7ab43917 --tool-followup --check build/clients/fa7e6c2630bc987ebe45c594eea6e7739d33268c3c4a2c764de189443eb3d383/q4t-responses-tool-followup.tar.gz
```

[同版读取器的普通和 beta 验证](../serve-background-client-20261228/README.md#原始回放)
