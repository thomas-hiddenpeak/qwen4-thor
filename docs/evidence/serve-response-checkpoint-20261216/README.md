# Responses 跨进程恢复

2026-12-16，A01、A07、A11、A12、Q01、Q02 的客户端 L1。
[独立包摘要](readback.json)为 `d54ed4531c7d466c3f15dfe74c1c12e6665b5764f9a2a2fe61f46a2595925349`。
见[取包和核验](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)及
[接入示例](../../../tools/serve_responses/README.md#cross-process-checkpoints)。
八个文件中只更新两种语言的 Responses 读取器和 TypeScript 声明。rev792 设备和旧任务保持原样。

## 要解决的问题

[前版](../serve-tool-policy-resume-20261216/README.md)保留同一进程中游标绑定的工具规则。
重建数字游标后，即使服务返回同一个响应 ID，应用也无法通过序号辨别原来的工具调用范围。
本轮对照在同一段已归档的程序化工具回答上重建游标。把要求程序调用的原请求及回显一起放宽，
再把答复改成直接调用 `call_direct`，四版 Python 和两版 Node SDK 均放行到序号 8。
新接口拒绝这项变更，可信序号保持在 1。所有测试均未执行工具。

## 使用边界

- 持久化应用自行提供至少 32 字节独立随机密钥、租户和任务组成的稳定作用域、来自本地可信记录的响应 ID。
  令牌使用 HMAC-SHA256，内部保存序号、已见输出、进度、模板版本和校验摘要。
  版本前缀、作用域、响应 ID、正文按此顺序以零字节分隔后认证，作用域和 ID 各限 512 个 UTF-8 字节并禁止空值和零字节。
  不写入密钥、原始声明、审批内容和媒体。令牌未加密，保存在应用私有存储，不发给模型或服务。
- 始终传入原请求和同一批可信工具历史、提案。摘要校验读取模式、工具、显式输出合同和模板，
  不证明用户正文、隐藏历史或工具副作用。JSON 数值拼写或罕见键排序引起跨语言摘要分歧时，保留原记录并用原客户端核对。
  不允许验签失败后自动降级为数字游标。已有数字游标仍可显式使用，需要绑定原约束时从起点重读已存事件。
- 仅提交已验证位置。未核实的工具流从此前的公开位置重读。已提交终态事件的游标禁止再次续读及隐式回查。
  如需显式查询快照，用同一 ID 的 GET 和独立资源读取器。空流回查本身不产生终态事件序号。
  应用按租户和任务原子保存最新进度、终态结果及工具派发账本，防止旧令牌回放和并发重复执行。

## 复核

[记录](observations.json.gz)来自两组离线 SDK 进程。全部写入进程退出后，由另一种语言的新进程续读。
使用[程序选择回包](../serve-program-choice-20261216/http.json.gz)和
[后台模板工具流](../serve-prompts-business-20261110/background-replay.wire)。
[构造变体](replay.py)时保留响应 ID。六个写入进程为相同输入导出相同令牌。
Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0 的每版读取 15 组后缀。

| 读取方式 | 合法通过 | 错误放行 | 拦截 | 验证终态后再读被拒 |
|---|---:|---:|---:|---:|
| 上版只恢复序号 | 18 | 72 | 0 | 未测 |
| 新版恢复签名检查点 | 18 | 0 | 72 | 18 |

每版各 3 个正例为原答复、仅改变键顺序、未指定版本的模板续读。12 个反例涵盖工具放宽、移除工具与选择、
声明和限制变化、关闭流检查、删除输出格式和替换模板版本。保留序号 1 或 2，正确续读到 17 或 30。
新旧各 102 个模拟 GET，均无 POST、外网访问、模型启动或运行时变更。
[定向单测与类型检查](checks.json.gz)包括 169 个 Python 和 160 个 Node 用例，
另用 TypeScript 5.9.3 严格检查正反例，见 [types.mts](types.mts)。

从仓库根目录运行 `python3 -IB docs/evidence/serve-response-checkpoint-20261216/verify.py` 核对已归档结果。
如需独立复跑，将两个已核验的包解压到构建目录，沿用[上版](../serve-tool-policy-resume-20261216/README.md)的六版 SDK 配置。
两个路径均指向各自解压后的 `tools/serve_responses` 目录。类型检查文件放在构建目录下，与解压新版的 `client` 同级。

```sh
case_dir=docs/evidence/serve-response-checkpoint-20261216
python3 -IB "$case_dir/replay.py" "$config" "$previous" "$current" "$output"
cp "$case_dir/types.mts" "$work/types.mts"
node "$tsc" --noEmit --strict --target es2022 --module nodenext --moduleResolution nodenext "$work/types.mts"
```

所有公开密钥字节只用于固定测试向量。生产应用必须使用独立密钥。
