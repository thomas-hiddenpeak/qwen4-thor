# 共享前缀读取超时的错误原因

2026-12-31 · [引擎 #1801](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1801)
· [配套回放 #202](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/202)

[普通推理优化 #1800](../qwen4-35b-read-overlap-20261231/README.md)
的独立评审指出，调用线程处理前一块成功后，若此时已超过下一次读取的期限，
原检查会把超时报成主动取消。两版均拒绝用下一块覆盖暂存区。
此次只修改成功回调后检查失败时的错误原因。沿用写入路径的截止时间优先级，
不覆盖回调已经返回的错误，不修改读写时序、期限、缓存格式或模型计算。

## Thor 主机 L2

在 `ff6efbd39140fe24450c6730e7b41b66b595bae1` 上先加入本次
[原生夹具](../../../tools/prefix_cache/storage_contract.cpp)，使用本机私有
SSD 目录、实际隔离工作进程和 4096 字节块。两版均在 500 毫秒的期限下
让调用方等待 550 毫秒，全程不提供取消回调。用不同的字节填充暂存区和
下一块载荷。

- [原失败](before-worker.txt)退出码 1。到期且没有发布新字节，仍返回
  `cache storage cancelled`。
- [修复版](after-worker.txt)退出码 0。得到 `cache storage time limit exceeded`。
  另验证前块复制失败保留原因、同一代工作进程随后读回正确内容，
  以及主动取消仍返回 `cache storage cancelled`。三个失败均保留调用前的
  暂存字节。原有 49 项会话、39 项共享缓存检查也通过，私有目录无残留。

[设备与身份](host.json)记录同一夹具、两版控制器及测试程序的摘要。
主程序构建和直接依赖检查通过。未启动模型或修改登记，未做 GPU 复测。
[五档与自然文本成绩](../qwen4-35b-read-overlap-20261231/README.md)
对应先前核验的程序 `13ccfdfd…16774`，本次构建的程序摘要另列。

在已配置的 Thor 引擎目录使用新的私有目录复现。回放在[配对工作区](../../DEVELOPMENT_WORKSPACE.md)
运行，仅读取已记录结果。回退可配对引擎 `ff6efbd39` 与工具 `c25e51e51`，
会恢复上述诊断误报。

```bash
cmake --build "$BUILD" --target q4t_prefix_storage_contract --parallel 6
timeout 60 "$BUILD/q4t_prefix_storage_contract" "$WORK/new-cache"
python3 -IB docs/evidence/qwen4-35b-read-deadline-20261231/verify.py
```
