# 项目标题和引用 · 16 文件独立包

[#1688](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1688) · [操作范围](../../SDK_METHOD_COMPATIBILITY.md#为一次写入或恢复保留原项目) · [源码和身份](readback.json) · [L1 回执](change-validation.json)

从可信引擎检出生成、核对，再[逐文件验证](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)解包后的应用目录。
本包取自 `aa6638fa9e5316abdd69494144e436c1490be3b2`。
Python 端更新读取器 `stream_client.py` 和写入助手 `write_client.py`，沿用同版 Node、声明与许可。
此项交付不改变服务登记。每份新包用六版 SDK 复核 1,440 组[项目查询恢复](project.json.gz)，与前版一致。
四版 Python SDK 的[配置对照](defaults.json.gz)另按包内可用入口运行。

```bash
python3 -IB tools/ci/client_handoff.py --project-title --build
python3 -IB tools/ci/client_handoff.py --project-title --check build/clients/481516f75ee20b2d2f73a55bd3383bc1b329c13cbb2807af60da94e1a04494d7/q4t-responses-project-title.tar.gz
python3 -IB docs/evidence/serve-client-dependencies-title-20261228/verify.py
```

## 恢复前检查

[前版](../serve-speech-contract-title-20261228/README.md)在适配器只在请求副本暴露可变默认头时可能读到后来修改的设置。
旧任务仍要保留原包、原键和断点。保持原项目、租户及底层传输不变，避免修改共享默认头。
不要在读写中途切换包。回退时可用原引擎提交复建并核实。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 7a1b33fb4bc299d78965b74cf8f14854dd73e0c8 --project-title --build
python3 -IB tools/ci/client_handoff.py --source-commit 7a1b33fb4bc299d78965b74cf8f14854dd73e0c8 --project-title --check build/clients/b69f6356d762a8c89244f32841c587f5794d9d4192ef8117e68b4aa8ee5fb8bc/q4t-responses-project-title.tar.gz
```

详见[包装器前后对照和独立客户端](../serve-client-dependencies-20261228/README.md#独立客户端与失联核对)。
