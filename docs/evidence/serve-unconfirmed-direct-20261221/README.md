# Upload 完成、取消与 ChatKit 会话取消的首次回包

[使用入口](../../SDK_METHOD_COMPATIBILITY.md#首次完成或取消上传) · [版本指引](guide.csv) · [输入与回执](change-validation.json)

#1111，A08、A09、A12，L1。通过完整源码交付 [Python、Node 和类型声明](helpers.json)。
设备 rev794 和独立 Chat 与 Responses 包不变。没有创建文件、撤销真实会话或发出网络请求。

## 应用边界

* 完成上传保留原 `part_ids` 的顺序和重复项，最多 8,192 个。MD5 省略和给值分开。
  用创建正文与 ID 核对上传，按原始字节数、文件名、用途、创建时间和保留期检查最终文件。
  服务在上传过期前提交文件。助手只能核对元数据，无法证明内容与分片一致。
* 取消上传发送一次空体请求。成功状态是已取消或已过期。完成和取消的成功回包不能互用。
* 取消 ChatKit 会话保留 `chatkit_beta=v1` 和原会话身份。只核对并返回对象类型、ID、期限与撤销或过期状态。
  不校验或交付其余会话字段。样本从历史状态构造，附加固定的占位字段，不保存会话凭据。
* 断线后不自动重试、跳转或查询。rev794 的 18 个组合继续标为 `unconfirmed`。
  [新版上传查询](../serve-upload-receipt-client-20261220/README.md)和[会话状态](../serve-chatkit-session-status-20261220/README.md)
  分别要求对应能力。事后状态无法证明原写入由谁触发。

## 验证

[用例](cases.py)复用历史 Upload 对象、分片 ID 与脱敏会话状态。完成请求的重复分片和 MD5 只验证发出内容。
Python 四版同步、异步和 Node 两版均用内存传输。使用固定测试密钥，支持工作负载身份的版本另验模拟令牌交换。
18 个入口与身份组合各 107 例，含 45 个上传完成、33 个上传取消和 29 个会话取消。

[共 1,926 次观察](observed.json.gz)，正常完成 144、取消 72、过期 36、错误回包拒收 1,026、发送前阻止 162、
断线 108、307、308、401、404、409、429、503 各 54。逐条检查路径、查询、头、正文、次数和结果。
[原有 120 条恢复规则](../serve-delete-direct-20261221/guide.csv)保持不变。
首次发送入口从 96 增至 114，抽核正常、错误和断线共 1,026 条，含本次新增 162 条。

```bash
d=docs/evidence/serve-unconfirmed-direct-20261221
python3 -IB "$d/verify.py"
python3 -B -m unittest tools.serve_responses.test_write_client tools.serve_audit.test_single_attempt_guide
node --test tools/serve_responses/test_write_client.mjs
```

Python 74 项与 Node 53 项通过。将 [类型检查](types.mts) 与 `write_client.d.mts` 放在同一工作目录，
执行 `tsc --strict --target es2022 --module nodenext --noEmit types.mts` 通过。校验器另接受 `--sdk`
及从版本标签到 Python 解释器或 Node 包目录的 JSON 映射，可在内存重新采集并比对。

退回 `970362481` 时使用原单次写入副本，应用自行核对原回包，避免记录原始会话。
