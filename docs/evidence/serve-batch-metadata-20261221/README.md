# Batch 的元数据键与原生解析保持一致

#1101 对应 A01、A09、A12。L1，本机 CPU。原生 `ParseBatchCreate` 通过 `ValidateChatMetadata` 核对元数据。
旧应用 Schema 额外要求键至少一个字符，导致真实可接受的元数据遭到拒绝。
从 `6a5639c240423397f909cbffbc0e015e220b5c65` 比对，只修改 Batch 创建与资源的 metadata 生成规则，复用 Chat 定义。
`null` 分支随共用定义移到前面。凭据库、其他应用和原生服务保持原状。

## 实测

* [原生测试](metadata.cpp)编译使用 g++-14、C++23、警告视为错误。11 组合法输入逐字段核对保留值，12 组反例收到 400。[样本](vectors.py)覆盖省略、显式空值、空字典、空键、空字符串、Unicode、16 对、64 和 512 字符边界、类型及超限。
* 使用[实际路径和引用](surfaces.py)核对两版 OpenAPI 的创建请求、创建资源、按 ID 读取、取消回包和列表。旧版的三个含空键样本在十个位置均误拒，新增单测在旧版复现六次失败。修正后 230 次判定与原生一致。[对照原件](observations.json.gz)保留旧结果。
* Python 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步，Node 6.34.0、7.47.0。内存传输核实 110 组 SDK 原始提交和按 ID 读回，验证请求字段和元数据投影。另有 120 组非法原参数在读取前被助手拒绝。模拟回包由样本构造，未启动服务、执行真实写入或验证持久化。

## 使用和回退

[提交示例](../../SERVE_ACCESS.md#batch-提交查询与丢失响应恢复)适用于仓库的应用 Schema 和内嵌版 OpenAPI。外部引用版仍指向原路径，需配套更新应用 Schema。
旧包内嵌文档未改。若回退，保留原始字段，由应用核实空键，不能为了通过旧版预检改写已提交的对象。

从仓库根运行 `python3 -IB docs/evidence/serve-batch-metadata-20261221/verify.py` 校验已存记录。重放时使用仓库的 Schema Python 环境，
令 `$plan` 指向[六版 SDK 环境映射](../serve-batch-snapshot-20261221/README.md)，执行以下命令。

```bash
d=docs/evidence/serve-batch-metadata-20261221
w=.q4t-work/batch-metadata-replay
mkdir -p "$w"
TMPDIR="$PWD/$w" g++-14 -std=c++23 -Wall -Wextra -Werror -ffunction-sections -fdata-sections -Wl,--gc-sections -Iinclude "$d/metadata.cpp" src/server/{batch_input,chat_storage_options,input_contract,output_schema,schema_decimal,http_response}.cpp src/io/json.cpp -o "$w/metadata"
"$Q4T_SCHEMA_PYTHON" -IB "$d/verify.py" "$w/metadata" "$plan"
```
