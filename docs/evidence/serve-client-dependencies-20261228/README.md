# Chat 和 Responses 单轮读取器 · 8 文件独立包

[#1688](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1688) · [操作范围](../../SDK_METHOD_COMPATIBILITY.md#为一次写入或恢复保留原项目) · [源码和身份](readback.json) · [L1 回执](change-validation.json)

从可信引擎检出生成、核对，再[逐文件验证](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)解包后的应用目录。
本包取自 `aa6638fa9e5316abdd69494144e436c1490be3b2`。只更新 Python 读取器，沿用同版 Node、声明与许可。
此项交付不改变服务登记。每份新包用六版 SDK 复核 1,440 组[项目查询恢复](project.json.gz)，与前版一致。
四版 Python SDK 的[配置对照](defaults.json.gz)另按包内可用入口运行。

```bash
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check build/clients/3acdd12a04b066ebf923f91a5c501b7e33cf5b644b5623fcd97ba23e2df637cd/q4t-chat-responses-handoff.tar.gz
python3 -IB docs/evidence/serve-client-dependencies-20261228/verify.py
```

## 恢复前检查

[前版](../serve-speech-contract-20261228/README.md)在适配器只在请求副本暴露可变默认头时可能读到后来修改的设置。
旧任务仍要保留原包、原键和断点。保持原项目、租户及底层传输不变，避免修改共享默认头。
不要在读写中途切换包。回退时可用原引擎提交复建并核实。

```bash
python3 -IB tools/ci/client_handoff.py --source-commit 7a1b33fb4bc299d78965b74cf8f14854dd73e0c8 --build
python3 -IB tools/ci/client_handoff.py --source-commit 7a1b33fb4bc299d78965b74cf8f14854dd73e0c8 --check build/clients/daf194530895b914b27d38bab531a31250c8aca333230ac7e4051ebfae65817d/q4t-chat-responses-handoff.tar.gz
```

## 独立客户端与失联核对

服务与 SDK 的交付路径分开。托管旧包按 [v1 和 v2 文件清单](../../../tools/serve_service/package.py)装入或保留 Evals 读取器。
[原生迁移](../../../src/service/native_service_pack.cpp)检查 v11 原件布局，rev798 主备[不再内置脚本客户端](../native-device-20261228/README.md#独立客户端与持久任务)。
[客户端打包](../../../tools/ci/client_handoff.py)和引擎的 [CI](../../../tools/ci/check_change.py) 仍读取引擎内对应文件。
保留引擎源码与历史验收入口，服务启动、恢复、CI 都无需工具仓。
现有四个应用归档不含 Batch 结果与 Evals 模块，使用这两组能力请从完整源码检出获取。
在对应引擎源码或独立工具仓用[18 项清单](batch-evals.sha256)核对客户端、声明、共用模块和 MIT 许可。
[Batch 操作](../../SERVE_ACCESS.md#一次取回-batch-文件和行索引)保留原请求、输入文件和摘要。
Evals 查回仅使用同一作用域、能力声明、原键和实际线上请求体，不自动补写。

### 变更与验证

* 引擎 `7a1b33fb4` 的两个 Batch 下载测试未通过。直接使用四版官方 Python SDK 均保持初始配置。
  仅在副本暴露默认请求头的适配器会共享这个可变映射。复用相同的
  [测试](../../../tools/serve_responses/test_adapter_headers.py)分别加载旧源码和新源码，
  模拟传输在首次 GET 后修改适配器设置。四版 SDK 的 Batch、Evals 和 Responses 各从第二次携带新值改为保留初值。
  显式空的原配置仍优先，不接收后来添加的操作控制头。
* [复核记录](clients.json)覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1。
  每版各通过 5 项包装器检查和 35 项 Batch、Evals 回归。完整源码的 1,120 组
  [原 SDK 配置](source.json.gz)与[改动前](../serve-sdk-project-defaults-20261222/after.json.gz)相同。
  [续答](../serve-client-dependencies-followup-20261228/README.md)与[项目标题](../serve-client-dependencies-title-20261228/README.md)
  两包各复核 1,040 组，本包复核 720 组。只运行包内入口。
* 独立工具仓文件通过引擎保留的 Batch 和 Evals 验收。六版 SDK 的[下载结果](../serve-batch-download-20261221/results.json.gz)
  完整对照 140 组、520 次模拟 GET。Node 6.34.0 和 7.47.0 各执行 Evals 的 44 次分页及恢复请求
  和 187 次字段核对。另有 17 项 Node Batch 用例通过。两版 Node 分别通过 TypeScript 5.9.3 严格检查
  Batch 索引、生成、下载和 Evals 用法。首轮两项失败记录保留，不以旧样例换掉现有断言。
* 这是本机离线客户端短验。未使用真实云账户，未加载模型，未重新发布设备包。
  复核时以原提交和其清单为一组。引擎侧独立执行上述 `verify.py` 即可复核留存结果。
