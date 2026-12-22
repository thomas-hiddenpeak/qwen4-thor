# 容器列表、Files 分页和缩页沿用同一项目

[A09、A12、Q01 · #1349](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1349)
· [读取与中断](../../SDK_METHOD_COMPATIBILITY.md#跨页读取容器与文件列表)
· [文件清单](readback.json) · [变更回执](change-validation.json)

## 两种遍历

[原版](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/f3db1c78d8e6cd1f83cd038adb88f8ce622ed9c4)
在容器翻页时重新从应用取得客户端副本。Files 保留了地址和静态密钥，但默认头仍可能来自可变的应用配置。
[修复后](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/b03311e10714e966db7631bebf2e4f1b8f4a5356)
一次遍历使用私有配置。动态密钥仍逐次获取，调用方负责维护同一租户并保证底层传输稳定。
中途更改共享 HTTP 默认头时 Python 停止后续访问。列表内容仍可能随时间变化。

* 容器使用[真实容器和同名对照](../serve-container-observation-20261220/README.md)。
  只读集合的两页，不访问单个容器或文件，不刷新闲置时间。读完之前不交付可见性结论。
* Files 使用[原生 Files 记录及受控变化](../serve-files-page-identity-20261220/README.md)。
  先交出 `file_a`，后续页按容量拒绝记录返回 503。页长从 8 缩到 4，仍以 `file_a` 为游标读取 `file_b`。
  断线或共享配置冲突时仅保留先前完成的页。重新调用时由应用传入最后处理成功的游标。

## L1 结果

Python 同步和异步各四版，Node 两版，均为本地模拟 HTTP 传输。
[Python 驱动](client.py)和 [Node 驱动](client.mjs)在请求间变更地址、前缀、密钥、项目、组织、默认头或环境。
包含逐次解析的动态凭据、共享传输变化、多值头和断线。逐个核对目标、方法、身份、过滤条件、排序、游标和次数。

| 操作 | 组数 | [原版漂移](before.json.gz) | [修复后漂移](after.json.gz) | 完成 | 停止 | 断线 |
|---|---:|---:|---:|---:|---:|---:|
| 容器 | 110 | 80 | 0 | 92 | 8 | 10 |
| Files | 138 | 63 | 0 | 112 | 16 | 10 |

原版 624 个 GET，修复后 592 个，差额来自停止后续请求。
233 项定向单元通过。容器 882 组、Files 486 组输出逐项匹配旧记录，包括工作负载身份和未授权拒绝。
[上传与 Batch](../serve-upload-client-snapshot-20261222/README.md)定向对照和旧回放结果一致。
未访问真实账户、加载模型、写入服务或更新设备。

## 取得客户端

完整源码提供两个入口。Files 依赖同版的写入与读取助手及示例模块。
[十文件独立包](../../SDK_METHOD_COMPATIBILITY.md#工具续答独立包)提供容器查询助手，未包含 Files 遍历。
`q4t-responses-tool-followup.tar.gz` 的 SHA-256 为
`0fc211b6dd52e495f85eb8f431747a1488d1904bc9b38caba8b673425b8b86ec`。仅 `write_client` 的两个实现变动。
[隔离解包](package.py)核验容器 882 组、上传 160 组、两种工具续答 1,760 组。
八文件包不变。恢复[上版十文件包](../serve-followup-project-20261222/README.md)时指定
`--tool-followup --source-commit f3db1c78d8e6cd1f83cd038adb88f8ce622ed9c4`。
旧客户端在整个遍历期间应隔离配置和运行环境。

执行 `python3 -IB docs/evidence/serve-page-project-20261222/verify.py` 离线核对。
在项目独占租约内给 [verify.py](verify.py) 追加六版 SDK 路径表，重采当前分页及旧驱动记录。
同一租约内给 `package.py` 依次传入归档和路径表即可核对实物。
