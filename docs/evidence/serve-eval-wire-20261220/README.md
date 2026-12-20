# Evals 结果查回与翻页的原始响应核对

2026-12-20 · [#971](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/971) · L1 ·
[包与文件摘要](readback.json) · [验收回执](change-validation.json) · [用法](../../SERVE_ACCESS.md#evals-读取与分页)

## 获取与回退

在对应主线版本从仓库根目录导出五个文件，保留 LICENSE。包不含 SDK，使用现有环境，
无需换设备包。Node 需要支持 JSON 解析回调的 `context.source`，采用 Node 22 或更新版本。

```bash
id=98b73b2c1d2da8bd2589e58ec9d59096430c512193b49c2b8dcaebb82e1486a7
mkdir -p "build/clients/$id"
out="build/clients/$id/q4t-eval-readers.tar.gz"
git -c tar.umask=0002 archive --format=tar --mtime=2000-01-01T00:00:00Z 'HEAD^{tree}' -- LICENSE tools/serve_responses/eval_client.{py,mjs,d.ts,d.mts} | gzip -n -6 > "$out"
printf '%s  %s\n' "$id" "$out" | sha256sum --check
```

解到单独目录使用。需要回退时，换回[上版五文件包](../serve-eval-model-usage-20261218/README.md)
`20f793f7d67a` 和原调用代码。回退版未提供 `checked_eval_reads`，请改用静态密钥、
在 SDK 解码前自行核对响应原文，保留上次已确认的游标和未决操作。不要重发原写入。
本包不更新 Chat、Responses、服务端和已登记 rev794 的主备程序。

## 能解决什么

- 只有首次写入带键且服务声明支持时，才按原身份、目标、键和正文加查回标记提交一次。
  工作负载身份认证的 401 刷新在 SDK 中另有一次发送机会。本次只保护查回请求，保留调用者原配置。
  401、冲突、重定向及断线均不转成重新创建。Node 的重定向被 Fetch 拒绝时可见连接错误。
- 查回和 GET 要求完整 200 JSON。拒绝范围回包、不符长度、头部冲突、非法 UTF-8、
  重复字段和取整后才会通过的运行计数。压缩由 SDK 传输层解码，不用解码后字节数比对压缩长度。
  核对运行的结果计数、用量与逐项结算。外部样本的数字和评分阈值沿用原合同。
- Python 在专用副本上启用严格验证，用 `checked_eval_reads(client)` 发命名 GET。
  仍需用 `with_raw_response` 和对应类型解析，翻页保留同一检查。关闭原客户端。
  对原客户端直接调用 `parse` 或只传解码后的对象，无法复核原始字段。
  Node 使用标准 SDK 返回的请求对象，详情核对 ID，分页核对所属集合，另传显式父 ID 可交叉验证。
  在标准 SDK 上，即使自定义 Fetch 不提供最终 URL，也会从原查询取游标。若出现多个游标或与显式游标冲突则拒绝。
  首次创建可返回 201，更新和取消也须核对原 ID。首次写入仍应使用[单次写入助手](../../SDK_METHOD_COMPATIBILITY.md#单次写入)。
- 假设使用官方 SDK 的标准传输层。SDK 升级时重验 Python 的认证重发及分页绑定、Node 的内部请求选项、
  身份标志和读取器。自定义代理在下游另发请求、原始压缩帧、真实身份提供方和服务重启均不在本次证据内。

## 复核

以[真实查回](../serve-eval-write-recovery-20261217/README.md)的定义、修改、运行初态和终态为输入，
逐项扰动回包。续页首条使用派生 ID，显式标为合成对照。固定 Python SDK 2.8.1、2.33.0、
3.42.1、3.55.1 的同步与异步，以及 Node SDK 6.34.0、7.47.0。每组是新旧版本的一对观测。

| 范围 | 六版 SDK 对照 |
|---|---|
| 查回 | 1,170 组，修复 652 组误收及 32 组合规媒体类型误拒。160 组原值返回、780 组拒绝异常回包，230 组保留服务或传输错误。含 8 组 Node 残缺 JSON 改为协议错误 |
| 认证 | 32 组工作负载身份由两次 POST 减为一次，保留第一次错误。40 组静态密钥仍为一次。Python 2.8.1 无该工作负载入口 |
| 详情、首末页 | 350 组，修复 196 组误收。60 组原值返回，290 组拒绝。另测第二页失败后显式重读 |
| 原合同 | [模型用量与评分](../serve-eval-model-usage-20261218/README.md)的 1,920 和 390 组在新版包上复跑，判定逐条一致。四版 Python 各 16 项，两版 Node 分别通过分页和必填字段套件 |

`python3 -IB docs/evidence/serve-eval-wire-20261220/verify.py` 核对源码、输入、调用及[固定观测](observed.json.gz)。
要重放，准备 SDK 版本表，以 `python-版本` 指向解释器，以 `node-版本` 指向 openai 包目录。
在独立工作目录中将前后两份包分别展开到 `old` 和 `new`，新版原包另存为 `new.tar.gz`，
为上述命令增加 `--sdk 版本表路径 --directory 工作目录`。仅用内存传输和固定凭据占位值。
