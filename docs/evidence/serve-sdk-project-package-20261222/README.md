# 单次写入和恢复的工具续答包

[#1354](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1354) ·
[操作和依赖](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包) ·
[四版 SDK 记录](../serve-sdk-project-defaults-20261222/README.md)。

[十文件包](readback.json)以提交 `39a90b9b3d4081057ed55f1e72d3602b07087271` 固定源码。
SHA-256 为 `6577fea7b4dbd209c2dc58d971167ed16b5a3a626e24f9ad636c1f0a64a4d711`。
相对[前版](../serve-page-project-20261222/README.md)只有 Python 的 `stream_client` 和 `write_client` 变动。
从独立解压目录复核 1,040 组请求与停止条件、336 组普通和 beta 业务及错误、288 组多页续答，
与同版源码一致。固定来源提交后重建的归档与受测字节完全相同。Evals 和 Files 等另取同版源码。

回退到 `0fc211b6dd52e495f85eb8f431747a1488d1904bc9b38caba8b673425b8b86ec` 时用
`--source-commit 8c503a6fb676a4f7d0fd19cec342d2fc54989c47` 和 `--tool-followup` 核实旧包。
不同项目须隔离 SDK、HTTP 客户端和进程配置，保留在途原件和签发时的读取器。不要把新包覆盖在旧目录上。

根目录运行 `python3 -IB docs/evidence/serve-sdk-project-package-20261222/verify.py` 离线核对清单。
如需重新采集，两种已核实的包放在同一个私有目录中，SDK 路径表按上方四版说明准备。
在同一项目独占租约内执行下列命令。

```bash
python3 -IB docs/evidence/serve-sdk-project-defaults-20261222/package.py \
  "$SDK_MAP" "$PACKAGES" docs/evidence/serve-sdk-project-package-20261222/readback.json
```
