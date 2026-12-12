# 程序化 Python 综合发行的两条源码

已将主线提交 `602e11252888f69051127ad7383bc4de849f47f7` 的 17 个原生输入，分别应用到 rev768 主包和独立回退包的实际父提交。每个增量 Git 源码包均在仅持有本角色旧对象的新仓库重新导入，再逐文件读取 1,148 个输入。两份源码都只改动这 17 个路径，回退包保留自己的三份评分实现。 [输入差异、源码提交及 Git 包摘要](scope.json) · [rev768 设备登记](../serve-container-count-release-20261212/issued.json)

| 角色 | rev768 协议摘要前 12 位 | 冻结协议摘要前 12 位 | 源码提交前 12 位 |
|---|---|---|---|
| 主包 | `43ffa0b126ce` | `50d0c64fd8a3` | `ba0e41bc59ff` |
| 独立回退包 | `9329cf6413db` | `4ad2463419e5` | `188c569909d8` |

主包的冻结协议与已做 L2 业务短验的程序一致。两包各 11 份公开 schema 可复用。随包 Node 类型文件从 `7cd10a17d2db` 更新为 `b101f332a189`，新摘要对应已严格编译的两版 Node 声明。设备上继续使用原 rev768 的可执行文件和资格记录。 [业务短验](../serve-direct-python-terminal-20261212/README.md) · [Node 读取器](../serve-program-python-sdk-20261212/node-types/node.json)

在仓库根目录运行 `python3 -IB docs/evidence/serve-python-runtime-freeze-20261212/verify.py`，可从原始输入摘要重算四个协议身份，同时检查误用主包协议、误带旧版 Node 类型这两个反例。 [基线输入](baseline-inputs.json.gz) · [核验程序](verify.py)

本机已准备的两个增量源包位于 `build/serve-python-runtime-freeze-20261212/candidate-02/{primary,fallback}/source.bundle`。复建时运行下列命令，并传入一个新的输出目录。每个包的前置对象是对应角色的 rev768 源码提交。后续阶段封包和登记使用实际新程序、容量资格和回退业务回执。 [准备程序](prepare.py)

```sh
python3 -IB docs/evidence/serve-python-runtime-freeze-20261212/prepare.py \
  --issued-build /home/rm01/.codex/worktrees/video-input-sdk-20261212/qwen4-thor/build/serve-container-count-release-20261212 \
  --paired /home/rm01/models/dev/qwen4-thor/.q4t-work/serve-container-count-release-20261212/paired \
  --out build/serve-python-runtime-freeze-20261212/regenerated
```
