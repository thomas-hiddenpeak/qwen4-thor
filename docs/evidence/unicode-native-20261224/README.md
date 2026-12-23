# 原生 Unicode、词表和回显

[问题 #1501](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1501)。
基线 `e357c7707`。离线执行[数据生成说明](../../../third_party/licenses/unicode/README.md)
可逐字节重建只读表。生产构建只需提交的表，运行时无需生成器。
保留原模型目录、分词器模式、特殊词和 BPE。

## 主机与对照

按主机项目要求提供已有系统头文件。在两个独立目录核对 ICU 缺席和开发对照模式。
第二个目录的 `NORMALIZATION_TEST` 指向未压缩的 Unicode 15.1.0 NormalizationTest.txt。
测试资产取自此前验收使用的只读词表。单独的语音对齐词典测试仍需 ICU。

```sh
cmake -S tests/host -B .q4t-work/native-only-text -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_DISABLE_FIND_PACKAGE_PkgConfig=ON
cmake --build .q4t-work/native-only-text --parallel --target q4t_unicode_native_tests q4t_pretokenizer_parity q4t_voice_consent_tests q4t_asr_tokenizer_tests q4t_tts_execution_tests
.q4t-work/native-only-text/q4t_unicode_native_tests
.q4t-work/native-only-text/q4t_voice_consent_tests
.q4t-work/native-only-text/q4t_pretokenizer_parity "$MODEL_DIR/tokenizer.json" > .q4t-work/native-only-text/stream
sha256sum .q4t-work/native-only-text/stream
cmake -S tests/host -B .q4t-work/reference-text -DCMAKE_CXX_COMPILER=g++-14 -DQ4T_TEST_ICU_REGEX=ON
cmake --build .q4t-work/reference-text --parallel --target q4t_unicode_reference q4t_pretokenizer_reference q4t_aligner_postprocess_tests
.q4t-work/reference-text/q4t_unicode_reference "$NORMALIZATION_TEST"
.q4t-work/reference-text/q4t_pretokenizer_reference
.q4t-work/reference-text/q4t_aligner_postprocess_tests
python3 -IB docs/evidence/unicode-native-20261224/verify.py
```

[核验记录](checks.json)中保留首轮 760 个偏移差异的计数和样例。最初只要分解末尾
有组合标记就延长编辑片段。当前依据后续标记能否在更低的组合类上形成新组合决定
是否需要延长。19,074 组规范样本各取五种形式，遍历 1,112,064 个标量的单独输入、
后接 U+0344 和混合组合标记三种上下文，再加 100,000 组固定混合输入。
与 ICU 74 对照的 3,531,562 个输入中，NFC、原始和目标编辑片段的起止位置全部一致。
逐标量比对属性、大小写展开及双向归一化边界。额外测试超出 Unicode 范围的 UTF-8、
取消、长组合标记排序、折叠扩展、组合链和韩文音节。超出 U+10FFFF 的编码直接拒绝。

两套预分词规则沿用[上轮的样本与基线](../native-text-20261224/README.md)，
13,606,330 段和 3,000 组词表及偏移结果一致。主模型 8 项，ASR、对齐与嵌入 19 项，
对齐后处理 8 项，语音同意 8 项，TTS 3 项及新增 Unicode 4 项全部通过。
五个独立构建目标没有 ICU 直接链接。主引擎的 ICU 符号限于日韩对齐所需的
七个文本及词边界函数。严格直接链接检查仍未通过。

## 工具补验

更新嵌入来源清单后，[首次托管检查](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51434475288/job/158935590490)
因没有 NumPy 失败。仅当该用例缺少 NumPy 时，选择器在临时环境安装 1.26.4。
在隔离目录用 `-S` 关闭系统包发现，模拟 GitHub 托管执行器，四项通用检查通过。
设备比对仍要求原来的 Torch 2.14.0+cpu。Thor 本机五项全过，移除托管标识后
缺少设备环境的对照按预期失败。见[工具记录](portable.json)。

独立评审发现 B1 模板探针直接构建分词器。补齐新 Unicode 实现、协议标识头和
现有消息合同的来源，实测以下请求生成 69 个词元，保留原始组合重音。该目标无
ICU 链接。补验不改变生产程序，复用下面的同一实机记录。

```sh
python3 -IB tools/ci/selected_unit.py tools/native_embedding/test_acceptance.py
cmake -S tools/serve_stage_b1 -B .q4t-work/b1-native -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_BUILD_TYPE=Release
cmake --build .q4t-work/b1-native --parallel
echo '{"contents":["hello e\u0301"],"request":{"model":"qwen3.8-flash-next","messages":[{"role":"user","content":"hello e\u0301"}]}}' | .q4t-work/b1-native/template_probe "$MODEL_DIR/tokenizer.json"
```

## Thor 业务

按[本机服务指南](../../../README.zh-CN.md#从源码运行本机监护服务)隔离状态，
一份[继承租约](lease.json)覆盖一次启动、所有请求与停机。核对
[业务结果](business.json)和[完整合成请求与响应](synthetic.json)。
固定 Chat 得到 42。第一次回显复用上轮的 19 个偏移。第二次先使用前版静态库
及新库对照带 ogonek 的大写 A、U+0344、分解重音及韩文音节的 ID 和原始字节偏移。
HTTP 回显与原文逐字节相同，9 个词元的字符偏移均与对照一致。三次调用均为
HTTP 200，进程已回收，端口关闭。首尾登记快照相同，起点复用上轮结束时的读数。

本次按 L2 交付源码。回退源码时一并恢复原版构建及 ICU 公共库。
未替换已登记程序，未验证长稳、性能、发布主备包或词典替代方案。
