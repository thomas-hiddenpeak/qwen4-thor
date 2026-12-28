# 原生引擎与独立研发工具

[English setup](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/3e3bd9281dd902f5a216b36ca27c6f4cd0d12651/README.md#prepare-an-isolated-checkout) · [使用手册](../README.zh-CN.md) · [变更流程](../CONTRIBUTING.md) · [设备状态](STATUS.md)

| 要做的事 | 工作位置 |
|---|---|
| 构建和运行默认 C/C++ 引擎、托管、恢复 | 引擎仓。使用[原生构建](../README.zh-CN.md#构建)或原登记包。无需检出工具仓。 |
| 使用独立客户端、回放和转换工具 | [工具仓](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md)。从根目录运行 `tools/client_handoff.py`。在途任务沿用签发时的版本。 |
| 执行研发脚本、旧客户端合同、评测、主机测试、历史验收和旧版构建 | 下面的独立工作区。按原路径运行 `tools/ci/`、`tools/evalscope/`、`tests/` 和 `docs/evidence/` 下的程序。 |
| 改代码、提交、出包和登记 | 对应的真实仓库与经核准的发行输入。临时工作区的提交仅用于读取和测试，禁止推送、签发或登记。 |

## 准备工作区

从可信且已提交的引擎根目录执行。使用 Linux、Git、Python 3.11 或更新版。
在新路径操作，预留一份源码树的空间。已有同版工具检出时可跳过克隆和切换，
先确认工具仓干净且 `HEAD` 等于工作流的完整固定版本。不要在别人的工作树里切换分支。

```bash
pin=$(awk '/repository: thomas-hiddenpeak\/qwen4-thor-tools$/ {getline; print $2}' .github/workflows/change-checks.yml)
test "${#pin}" = 40 &&
  git clone --no-checkout https://github.com/thomas-hiddenpeak/qwen4-thor-tools.git .q4t-work/pinned-tools &&
  git -C .q4t-work/pinned-tools switch --detach "$pin" &&
  python3 -IB .q4t-work/pinned-tools/tools/engine_workspace.py --engine . --output .q4t-work/qa
```

最后一步可离线执行。工具从两份工作流读取同一固定提交，检查清单、文件模式、Git 对象与
SHA-256，拒绝源码冲突。缺少旧对象的浅克隆仅导入所需对象。临时索引生成本地提交，
独立检出共享 Git 公共目录及 GPU 锁。工作区不会跟随主仓移动或复制未提交修改。
切换提交后另选新输出目录。`--base` 与选择器的配套用法见[贡献指南](../CONTRIBUTING.md#从问题到提交)。

## 核对身份与交接

以下命令在引擎根目录执行。先核对真实提交，再分别核对引擎记录与复原后的工具来源。

```bash
qa=.q4t-work/qa
test "$(git -C "$qa" rev-parse HEAD^)" = "$(git rev-parse HEAD)" &&
  test -z "$(git -C "$qa" status --porcelain)" &&
  python3 -IB "$qa/tools/ci/serve_handoff.py" --ref HEAD^ --check &&
  python3 -IB "$qa/tools/ci/serve_handoff.py" --check
```

`HEAD^` 是实际引擎提交。旧客户端成员已移走，`standalone_client` 为 `null`，另两项 `matches_tree` 为 `false`。
`HEAD` 是本地复原的工具与引擎组合。给两条交接命令追加 `--json` 可分别查看[来源核对](GOVERNANCE_ROLLOUT_2026-12-16.md#核对交付状态)。
交接须记录引擎真实提交和工具仓固定提交。核对已停机的登记须从实际设备根传入
`--installed "$PWD/build"`，长稳前另按[设备交接](DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口)
复核空间和原操作目录。工作区没有复制设备登记、客户状态或运行密钥。
交接自检不会启动模型。原操作目录和证据均须保留。

开发验证在工作区内构建时，输出写进其 `.q4t-work/` 或 `build/`。
所有 GPU 或 HTTP 验证按[互斥约定](../AGENTS.md#硬性约定)经工作区中的
`tools/evalscope/gpu_exclusive.py` 在同一租约下执行整个阶段。子进程从该工作区启动。
若使用引擎仓构建的程序，传入绝对路径。不要从独立克隆另取一把锁。
历史程序可能操作设备或恢复服务，阅读回执不需要运行当时的业务驱动。

## 原路径与回退

[#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491) 以
[分离前引擎](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/020d6b9b64521c2de5171b73578774c6e4e2c06f)
和[工具仓清单](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/sources.tsv)
逐项核验。首批清单 SHA-256 为 `3701d4d98e5da1a3cf7cc70c58bac1cba085fe6515398b63ed952f003962af3f`。
五列分别记录 Git 模式、对象、内容摘要、旧路径和工具仓路径。45 项复用同一文件，
10 项同名异版按原字节单独保存。工作区还原全部 7,272 个路径和 9 个可执行位。

| 首批从引擎检出移走的内容 | 路径数 |
|---|---:|
| Python 6,002、JavaScript 741、TypeScript 93、Shell 60 | 6,896 |
| Python 生成模板 | 235 |
| 文本快照和压缩脚本，含双后缀 | 136 |
| SDK 和协议包的依赖描述 | 4 |
| 内嵌旧 Python 引导的可选 C++ 分派器 | 1 |

原始日志、协议和模型测试夹具、校验数据、历史 Git 证据包、补丁、文档和许可留在引擎。
`tools/` 中还包括原生程序、C/C++ 和 CUDA 模板、构建配置及数据。
CI 配置保留安装和调用命令，C++ 合同中的用户程序文本用于测试隔离执行。
历史文档和日志按当时的路径阅读。缺少程序的相对链接可在工作区或原提交打开。
本阶段允许 C/C++ 库和隔离运行用户程序所需的 CPython、QuickJS。详见[依赖边界](ARCHITECTURE.md#生产依赖边界)。

需要核对首批迁移时，使用含分离前提交的引擎历史和上述固定工具版本。
下列命令检查原清单，在当前配套工作区复查发行查询记录，再从当时的
[配对验收提交](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/a3855e8c6dd5dad8799b0875e79bef6ce04af2e7/docs/evidence/serve-paired-stores-20261223)
复核包含九个反例的历史记录。需要本地保有该提交。该记录固定旧版 `chat_client.py`，
使用新版客户端将触发原有的摘要检查。分离前检出与当前工作区均会拒绝错误版本。

```bash
python3 -IB .q4t-work/pinned-tools/tools/engine_workspace.py --engine . --check-origin
(cd .q4t-work/qa && python3 -IB docs/evidence/serve-lookup-pending-20261228/verify.py)
git worktree add --detach .q4t-work/paired-stores a3855e8c6dd5dad8799b0875e79bef6ce04af2e7 &&
  (cd .q4t-work/paired-stores && python3 -IB docs/evidence/serve-paired-stores-20261223/verify.py)
```

仅在独立工作区内复现旧版 `-DQ4T_ENABLE_LEGACY_SERVICE=ON` 或
`-DQ4T_ENABLE_LEGACY_SHELL=ON`。构建目录也须位于该工作区，旧版 Shell 按
[原配套说明](../tools/serve_responses/shell_runtime/README.md)准备。复核原签发身份时取回原提交、
原包、原工具与原任务目录。分离前版本可用 `git worktree add --detach .q4t-work/before-split 020d6b9b64521c2de5171b73578774c6e4e2c06f`
另行检出。设备回退按[停机交接](evidence/native-device-20261228/README.md)执行。
切换源码不会改变设备。清理临时工作区前先核对活动进程、未跟踪及忽略文件、证据路径和未提交修改。
只对已确认可丢弃的工作区使用 `git worktree remove .q4t-work/qa`。

## 跨仓核对发行输入

[原件分离](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1708)完成后，
[工具仓读取器](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/3fdc8961328daaf6fe8f2bff6d3bbea4b15e2919/tools/engine_evidence.py)
按每份回执实际签发时的引擎提交读取两份工作流，再检查工具清单和原路径、执行位、文件内容。
`source_commit` 和每份回执的 `commit` 均为真实引擎版本。`tools_by_engine_commit`
记录各自的工具版本，分离前为 `null`。`reader_revision` 是本次使用的读取器版本。
仅修改回执权限不会重新签发。版本冲突、缺少原件、来源不明或摘要不符时停止复用。

首批迁移核对可直接从含原始历史的引擎根目录重放。工具仓也需保有比较区间所用的版本。
以下比较只读 Git 对象，不加载模型、执行历史验证器或写入登记。

```bash
python3 -IB .q4t-work/pinned-tools/tools/engine_evidence.py --engine . \
  --since-commit 020d6b9b64521c2de5171b73578774c6e4e2c06f \
  --source-commit 2e7beac6dfd3cf1cb47989ca3ecf25afb5cd3c3f --discover-receipts --impact
```

`source_delta.inputs` 中应只有两份 CI 配置。两份待合批回执的 `changed_artifacts`
都为空。早期工具直接比较两棵原生树会多报 3,279 项输入和两个缺失验证器。
后续工具提交 `3fdc8961328daaf6fe8f2bff6d3bbea4b15e2919` 的
[清单](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/3fdc8961328daaf6fe8f2bff6d3bbea4b15e2919/engine/sources.tsv)
中有两份文件与首批不同，即 `tools/ci/release_evidence.py` 及其单测。
该版清单 SHA-256 为 `8ef57f1f11c2d300c57ce86ad5324db827ad21c4bae4eb5ffb90b03386b3a11b`。
初次迁移的逐件原样校验与后续修复分开保留。回退旧工具时同步还原两个固定版本。
签发检查仍需使用能核对跨仓来源的读取器，旧版只用于重现当时的检查。

## 独立 CPU 合同检查

[工具仓 `1ab1bbb6b`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/1ab1bbb6b32937f6650bbf9e52857e194510ab84/engine/sources.tsv)
核对 7,273 个路径，清单 SHA-256 为 `027018084a719f59c6f6d791b8acc0512460a1717e156a7bc10627bb2b9a24e6`。
本版新增一份验收程序，更新两份选择器相关程序和一份构建回归。引擎目录内的输出必须
放在该目录下的 `.q4t-work/` 内，外置临时盘可用自己的 `.q4t-work/`。禁止复用已有目标目录。

改动 `cmake/ChatProtocolIdentity.cmake` 会触发脚本和工程模式检查，保留原 L2 要求。
[Chat 与 Responses 的核对步骤](evidence/serve-cpu-contract-20261228/README.md#回放)
包括原记录复核、用新头文件构建和重放。早于本次修复的脚本模式可能在设置
METEOR 编译选项时报错，不能据此跳过校验或使用别版生成头。

## 维护工具版本

研发工具改动提交到工具仓。保留原证据对应的提交、旧版本路径与许可，核对
`engine/sources.tsv` 的来源和工具仓独立测试。公开版本可复取后，再用引擎 PR 同步
`change-checks.yml` 和 `host-checks.yml` 的完整固定提交。CI 在临时检出中还原比较双方，
分别采用各自版本，执行原变更选择器。首次分离的基线直接核对旧树。不同版本比较要求工具仓包含双方历史。
工具或版本核验失效时停止本次研发验证并保留现场。已登记的服务继续独立运行。

## 模型位置迁移验收

[工具仓 3e3bd9281](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/3e3bd9281dd902f5a216b36ca27c6f4cd0d12651/engine/sources.tsv)
核对 7,276 个路径，清单 SHA-256 为 `0469de5c573582f89fe2cceaaeb733147cd2c828b8f8e96522c7d9c5b8d2bd69`。
在配套工作区运行 `python3 -IB docs/evidence/managed-model-binding-20261229/verify.py`，
离线复核[迁出、故障接管和回迁](evidence/managed-model-binding-20261229/README.md)。
不读取模型，不向设备写入核准或部署记录。旧记录仍使用原工具版本。

## 标准 NVFP4 验收

[本轮清单](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/63523ab4304c70fe0db945aaf27eeed49d5094c5/engine/sources.tsv)
共 7,275 项，SHA-256 为 `6b65ec831d2f302d10dfa2b32995229e6b7dfc05ce33aea4b137fba0cdf3c302`。
在配套工作区运行 `python3 -IB docs/evidence/flash-nvfp4-20261229/verify.py`，
可离线复核[两种布局的 Thor 记录](evidence/flash-nvfp4-20261229/README.md)。
客户端和此前发行的来源固定版本保持不变。

## 输入页与独立包

[工具仓 `b62cc3141`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/engine/sources.tsv)
核对 7,274 个路径。清单 SHA-256 为 `18186344636b5e9fa1208c6660b4014c383937dfb87b9d324a827c8193e97466`。
新增一份[分页回执](evidence/serve-projection-20261228/README.md)核验程序，更新两份共用客户端和两份测试。
在配套工作区运行 `python3 -IB docs/evidence/serve-projection-20261228/verify.py`。应用使用
[工具仓四包](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/clients.json)，在工具仓根目录运行 `tools/client_handoff.py`。
配套工作区中的 `tools/ci/client_handoff.py` 读取历史引擎登记，十和十六文件包停在前版。
回退时按[签发记录](SDK_METHOD_COMPATIBILITY.md#核对应用目录)取回原客户端，保持原操作目录。
