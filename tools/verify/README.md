# tools/verify/ — 合同检查与数值辅助对照工具

执行顺序与接受条件以 [EVALUATION.md](../../docs/EVALUATION.md) 为准。
性能优化先通过真实HTTP E2E；缺陷修复和结构治理可先做直接合同检查，
再验证受影响HTTP行为。专项通过不替代质量与五档性能验收。
本目录保留历史比较方法；脚本 PASS 不能单独证明全模型精度或无回退。

C++ NVFP4 W4A4 与 transformers 参考的差异可能来自激活量化、浮点归约、
算子实现差异或实现错误，不能预先认定“就是量化噪声”。全模型、覆盖目标
分支的相同输入对照才有意义：例如 T=8 或 256 不覆盖 2048 预算后的稀疏
选择路径。首个 full-attention 层出现不等于稀疏分支已经被验证。

## 图像与视频预处理夹具

使用[独立工具仓](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/0fab4486801672c7d089206cca36918565099c1a)
的 CPU 生成说明，在模型目录外新建图像与视频输出目录。运行 `vision_processor` 和
`video_processor` 测试前，分别把 `Q4T_IMAGE_FIXTURES`、`Q4T_VIDEO_FIXTURES`
设成这两个目录的绝对路径。未指定时沿用源树 `tools/` 下的已有夹具。
不下载模型，不随源码提交生成的数据。处理器测试与完整视觉塔验证分别记录。

## MoE 路由轨迹格式检查

[轨迹工具](../trace/README.md)提供受控HTTP路由采集、来源与完整性检查、
逐层频次分析及实际取消/故障验证入口。公共检查只覆盖host合同；
真实采集、HTTP输出、开启开销与缓存可行性分别验收。

## serve入口与能力检查

`serve_options/run.py --binary BUILD/q4t --quality-run QUALITY_RUN --output
.q4t-work/serve-entry-check`验证真实CLI在加载前拒绝非法参数，并启动默认
及显式媒体两种服务，检查实际单槽、视觉加载开关、文本SSE及默认媒体拒绝。
需要Thor和已有1024-token质量夹具；媒体开启仅验证加载与文本，不代表
媒体生成验收。无需权重的参数/能力组合合同同时进入公共host CI。

## Model设备内存所有权

`model_owner/run.py`在Thor上链接指定构建的真实库，检查空对象、部分
加载失败及重试、分配失败、拒绝覆盖已加载模型和完整加载/销毁。
追踪cudaMalloc/cudaFree，拒绝重复释放或残留分配；无CUDA直接失败，
不计SKIP。需只读模型权重，不是公共host CI，也不是性能测试。

```bash
python3 tools/verify/model_owner/run.py --build build \
  --model /path/to/model --output .q4t-work/model-owner-check
```

## 稀疏注意力布局逐位对照

`compare_sparse_attention_layout.py` 仅在完整质量和五档性能 HTTP 已通过、
人工接受性能且 `acceptance.json` 中 `performance_accepted=true` 后使用。
工具检查退出状态和 q4t 二进制摘要，不替代人工判断性能是否回退。

```bash
python3 tools/verify/compare_sparse_attention_layout.py \
  --accepted-root .q4t-work/e2e/sparse-padding-20260920 \
  --baseline-ref 6c9fbd6 \
  --output .q4t-work/e2e/sparse-padding-20260920/numerical-new
```

从指定 Git 提交和当前源文件原样提取转换函数及 attention kernel，各放
独立 namespace 编译；保存两份源代码、摘要、命令、构建与运行日志。
这是源码级 CUDA 数值对照，不是从两个生产二进制抽取机器码。fixture
固定 hd=256、GQA 24/2、KV page=16，1/3/12 行，nsel 为
0/1/3/15/16/17/31/32/33/2048/2049/2051；包括非连续页、单序列及非平凡
多序列 ID，先以不同哨兵填充输出再比较完整有限 BF16。无计时或 bench。
该工具不检验 top-k 选取、模型 logits、并发调度或多模态语义。

## 当前脚本限制（2026-09-20 审计）

- tau 从本次候选误差反推；误差变大也可能抬高阈值、减少 confident 位置，
  因而不是独立校准的无回退门槛。
- A/B 分别要求高 gap 位置不翻转、翻转位置 gap 不高，实质上是同一约束。
  多个标签不构成独立证据。
- C 含历史误差下限，误差更小也可能被判 REVIEW；不得为了 PASS 增大误差。
- compare_logits.py 使用最短 T 截断；调用者必须先确认两侧形状、token
  序列、模型层数和配置一致，不能以截断后的比较掩盖缺失位置。
- 即使 logits 误差较小，也需结合明确答案的 E2E 和实际任务质量；完整
  greedy 文本不同不自动证明精度下降，文本稳定也不自动证明精度保持。

脚本当前行为如下，作为历史诊断口径记录，不提升为新的验收标准。

## 三判据 (compare_logits.py)

对同一 prompt 的 prefill logits, 逐位置:
- **l2_rel[t]** = ‖L_cpp[t]−L_ref[t]‖ / ‖L_ref[t]‖
- **argmax match** (C++ vs 参考)
- **参考 gap g_t** = L_ref[top1] − L_ref[top2]
- **噪声 delta_t** = (L_cpp[top2]−L_cpp[top1]) − (L_ref[top2]−L_ref[top1])

阈值 `tau = 3 * std(delta)` (对全部位置)。判据:
- **[A] 历史高 gap 检查**: 每个 CONFIDENT 位置 (参考 gap > tau)
  argmax 必须全对；检查可提示问题，但不能排除系统性错误。
- **[B]** 每个 argmax 翻转都是 near-tie (gap ≤ tau): 参考自身在该位置就在
  本次误差估计范围内；不能由此认定 C++ 的不同 token 一定正确。
- **[C]** l2_rel 在 W4A4 噪声带 (mean ~0.2, max < 0.75)。

退出码: A∧B∧C 全 PASS → 0, 否则 1。

## 用法

```bash
# 完整 48 层基线 (推荐; ~数分钟, CPU 参考 lazy dequant)
python3 tools/verify/verify_logits.py \
    --prompt "The capital of France is ..." --layers 48 --tokens 256 \
    --out .q4t-work/verify48

# 快速冒烟 (4 层, 含首个 full_attention; 注意 prompt 需足够长才有
# confident 位置, 否则判据 [A] 无法验证 greedy)
python3 tools/verify/verify_logits.py \
    --prompt "..." --layers 4 --tokens 256 --out .q4t-work/verify4

# 用现成 token 序列 (跳过 encode)
python3 tools/verify/verify_logits.py --ids-file .q4t-work/prompt.txt --layers 48 \
    --out .q4t-work/verify_ids
```

Pipeline (verify_logits.py 自动编排):
1. encode prompt → token ids (transformers tokenizer, 与 C++ BPE 同源
   tokenizer.json);
2. **C++ dump**: `q4t_tests model_forward_dump_decode`
   (env: `Q4T_MODEL_LAYERS` / `Q4T_DECODE_STEPS=0` / `Q4T_DECODE_PROMPT_FILE`
   / `Q4T_DECODE_OUT`) → `<out>.prefill.bin` (T×vocab f32);
3. **参考 dump**: `ref_dump.py` (逐层 lazy dequant, 支持全 48 层;
   env: `Q4T_REF_LAYERS` / `Q4T_REF_PROMPT_FILE`) → `<out>.logits.npy`;
4. **对比**: `compare_logits.py <cpp>.prefill.bin <ref>.logits.npy`。

## 文件

- `verify_logits.py` — 主驱动 (encode + 两侧 dump + 对比 + 退出码)。
- `ref_dump.py` — 参考 forward (transformers qwen4_exp 类 + 真实权重,
  51 GB PLE nn.Embedding 换成 sidecar gather, 路由专家逐层 lazy dequant
  控内存峰值 ~23 GB)。
- `compare_logits.py` — 三判据对比 (自包含, 带退出码)。

## 覆盖范围

- **纯文本 prefill logits**: 本目录 (C++ vs 参考, 全 48 层)。
- **decode 路径**: 见 LOG.md 2026-09-06/07 (E1–E10 实验链, 增量自洽
  0.000173 / 对参考等距; C++ vs 参考 16 步 12/16 argmax, 不匹配均
  near-tie)。
- **多模态**: 走另一条已闭合验证链 — ViT CUDA vs numpy l2_rel (image
  0.0317 / video 0.0206, 纯 BF16 精度) + 3D MRoPE 差分
  (tools/mrope_diff_test.cpp vs [mrope_ref.py](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/cf482a4424d24d790379ff1234c2d84153386db4/tools/mrope_ref.py), 63 坐标逐位一致)。多模态
  的端到端 logits 对比 (含视觉特征注入) 尚未纳入本 harness, 属后续扩展。

## 校准基线 (2026-09-12, 完整 48 层)

prompt = "The capital of France is a city known for its art, history, and the
river Seine that flows through it. ..." (79 tokens), `--layers 48`:

```
argmax match: 71/79 (89.9%)
l2_rel: mean 0.1402  max 0.2800  p99 0.2258
noise delta: std=0.5522 -> tau=3sigma=1.6567
[A] CONFIDENT-position argmax: 44/44 PASS   (主判据)
[B] 8 mismatches, all near-tie (max gap 0.368 <= tau 1.657): PASS
[C] l2_rel band: mean 0.140 (48-layer ~0.14), max 0.280 (<0.75): PASS
OVERALL: PASS
```

判读: 44.3% 位置是参考 near-tie (gap<tau), 这些位置选哪个 token 都在噪声内;
C++ 匹配全部 44 个 confident 位置 + 44 个 near-tie 中的 36 个 (≈50% 随机 +
少量), 无系统性错误。差异纯为 NVFP4 量化噪声。

**l2_rel band 与层数相关** (噪声逐层累积): 4 层 ~0.05 / 16 层 ~0.21 /
48 层 ~0.14。`compare_logits.py` 的 [0.10, 0.35] band 按完整模型校准; 短层
smoke 可能低于下限 (此时 [C] 仅供参考, [A]/[B] 才是真信号)。
