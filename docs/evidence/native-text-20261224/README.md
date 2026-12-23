# 本机原生预分词核验

[问题 #1499](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1499)
在主线源码中替换两套固定正则的执行过程。旧版基线为 `60a9cb90f`。模型元数据、
NFC、BPE、特殊词、服务端互斥和字节偏移转换保留原合同。

## 差分和反例

使用已配齐主机项目头文件路径的独立构建目录。下列参考目标只供开发对照，
`Q4T_TEST_ICU_REGEX` 默认关闭。生产程序无需 ICU 正则库。

```sh
cmake -S tests/host -B .q4t-work/text-host -DCMAKE_CXX_COMPILER=g++-14 -DQ4T_TEST_ICU_REGEX=ON
cmake --build .q4t-work/text-host --target q4t_pretokenizer_reference q4t_pretokenizer_parity --parallel
.q4t-work/text-host/q4t_pretokenizer_reference
.q4t-work/text-host/q4t_pretokenizer_parity "$MODEL_DIR/tokenizer.json" > .q4t-work/current-pieces
git show 60a9cb90f:src/text/tokenizer.cpp > .q4t-work/prior-tokenizer.cpp
g++-14 -std=c++23 -Wall -Wextra -Werror -O2 -Iinclude tests/pretokenizer_parity.cpp .q4t-work/prior-tokenizer.cpp src/io/json.cpp -licui18n -licuuc -o .q4t-work/prior-pieces
.q4t-work/prior-pieces "$MODEL_DIR/tokenizer.json" > .q4t-work/previous-pieces
cmp .q4t-work/current-pieces .q4t-work/previous-pieces
python3 -IB docs/evidence/native-text-20261224/verify.py
```

[主机记录](checks.json)含两个模式在全部 Unicode 标量所在上下文和固定混合样本的
13,606,330 个片段。验证了长串取消和回调终止。用实际主模型词表分别开启和关闭
特殊词识别，共比较 3,000 组 ID 与原输入字节偏移。主机独立目标和实际生产静态库
两次均与旧版输出流相同。旧版实物在新默认链接检查中被拒绝。新引擎去掉了
`libicui18n`，严格目标仍报 `libicuuc`，公共 Unicode 能力仍需迁移。

主机项目首次配置缺少 archive.h，补用已验构建的头文件路径。第一次未指定语音词表，
10 项失败。使用此前实际验收的只读资产后，主模型 8 项，ASR、对齐与嵌入 19 项，
对齐后处理 8 项，语音同意 8 项，TTS 3 项通过。词表摘要按 ASR、对齐、TTS 顺序，
每组为 vocab.json、merges.txt、tokenizer_config.json。旧用例名中的 reuses_regex
为发行清单保留的历史名称，当前检查取消后再次编码。

## Thor 短验

按[本机服务指南](../../../README.zh-CN.md#从源码运行本机监护服务)使用独立目录和
[一份继承租约](lease.json)，原生前台启动一次，检查就绪、拒绝重复启动、模型列表、
Chat、原文回显及停止。用[合成请求与响应](synthetic.json)复核
[业务记录](business.json)。Chat 得到 42，Completions 回显包含分解重音、中文、
缩写、连续空白、换行和补充平面字符。19 个提示词元的字符偏移均与旧版字节偏移换算
结果一致。就绪和两次响应后，四类进程抽样均未映射 ICU 正则库。未声称连续跟踪。
进程已回收，端口已关闭。登记前后核对复用上一阶段结束时的 rev796 快照，
当前身份与停止意图一致。未更换设备程序或启动长稳。回退源码时保留旧版的 ICU 依赖
与配套的本机程序。请勿覆盖已固定身份的可执行文件。
