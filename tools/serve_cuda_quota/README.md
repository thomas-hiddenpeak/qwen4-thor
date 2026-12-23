# CUDA申请额度核心

本目录保留 CUDA 申请额度账本的独立探针和 2026-11-04 的验收记录。
常规发行的 `q4t serve` 已接入该账本。`--cuda-allocation-limit-mib`
默认取 `auto`，按 `mem_fraction` 和 Linux 报告的总内存计算本进程的申请字节上限。
可在 `/v1/config` 读取生效值。支持的申请接口、显式配置和指标见[生产接入说明](../serve_cuda_quota_integration/README.md)。

2026-11-04已完成[核心限定验收](../../docs/SERVE_CUDA_QUOTA_CORE_RESULT_2026-11-04.md)：
26有效CPU/4驱动/6保管CPU，修正后4 native/112MiB/14检查点通过；
原发布时序失败和GPU ENV_ABORT保留。下列build/cpu/prepare/execute
已执行，不重复运行或覆盖。离线查看/复核，不发HTTP或调用CUDA：

```bash
python3 -B tools/serve_cuda_quota/report.py check
python3 -B tools/serve_cuda_quota/report.py verify-archive
```

`check`要求本阶段当前来源/默认身份仍在；默认后续更新时用
`verify-archive`复核冻结原件及保留的本机二进制。不要修改已绑定
SHA的`report.py`来迁就新结果。

开发验证只有下列显式入口，没有timer、常驻服务或自动重试：

```bash
python3 -B tools/serve_cuda_quota/stage.py build
python3 -B tools/serve_cuda_quota/stage.py cpu
# 实现/验证工具形成阶段提交后，冻结GPU身份；四个小探针，不加载模型。
python3 -B tools/serve_cuda_quota/stage.py prepare
python3 -B tools/evalscope/gpu_exclusive.py \
  --output .q4t-work/serve-cuda-quota-core-20261104/lease -- \
  /usr/bin/python3 -B tools/serve_cuda_quota/stage.py execute
```

输出目录只创建一次，失败保留，禁止删掉原件后重试。`check`只读
检查源/默认pair/day身份，不调用CUDA、模型或HTTP。CPU可按case名
定向运行`.q4t-work/serve-cuda-quota-core-20261104/build-v2/quota_host_contracts`
，重验必须另存记录，不覆盖原CPU结果。

账本采用固定容量表，申请前同时预占表项和字节；后端失败且没有
返回指针才允许退额。未知所有权保留并拒绝新申请，已知的其他live
资源可以清理。核心析构不进行CUDA调用，不自动释放或重放未知项。
请求字节为正数；CUDA零大小/null free兼容语义留给后续边界适配。

接线必须遵守：所有实际物理申请（含startup owner的Backend）只
记一次，预留指针交付不重复记账；`queue=0`为device同步，非零
queue token须按stream生命周期唯一，不能直接使用会复用的原始
handle。异步free保留pending，只有先capture再成功同步覆盖到的
账目才退额。event/stream销毁、后发free或失败同步均不能冒充完成。
async分配要求async free加同步，不把其cudaFree当作隐式完成保证。

生产入口经链接包装器计量 CUDA 申请。驱动或动态库内部的申请、普通 host 堆、
文件缓存和内存池保留的后备存储属于其他计量范围。流同步可以释放本进程的
申请额度，此时 CUDA 池仍可能保留相应的物理内存。[Thor 池与配额实测](../../docs/evidence/serve-resource-pool-quota-20261202/device.json)

初轮25 CPU/4驱动通过的`cpu/`和`build/`保持。随后定向复现释放
已到达CUDA、尚未发布账本时的合法地址复用误判，原失败保存在
`publication-repro/`；修正后26 CPU/驱动验证写入`cpu-v2/`和
`build-v2/`，不覆盖初轮。GPU次数和大小预算保持。

首轮4 CUDA探针虽本地通过，外层guard由于短进程被过早回收而
ENV_ABORT；原件不追改。当前按[保管修正合同](../../docs/SERVE_CUDA_QUOTA_CORRECTION_2026-11-04.md)
执行唯一额外4探针，沿用相同native探针和CPU核心身份。新入口如下，
仍是显式操作，不在旧目录重跑：

```bash
python3 -B tools/serve_cuda_quota/correction.py cpu
python3 -B tools/serve_cuda_quota/correction.py prepare
python3 -B tools/evalscope/gpu_exclusive.py \
  --output .q4t-work/serve-cuda-quota-core-20261104/lease-v2 -- \
  /usr/bin/python3 -B tools/serve_cuda_quota/correction.py execute
```
