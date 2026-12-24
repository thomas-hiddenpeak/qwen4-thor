# 转录统计与 PNG 编码共用原生 C++ 实现

[#1511](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1511) 在主线源码按 L2 验收。
本次没有发行或切换登记。rev796 保留原有运行库和停止意图。

## 实现与取用

[编码器](../../../src/io/deflate.cpp)按 [RFC 1950](https://www.rfc-editor.org/rfc/rfc1950.html)、
[RFC 1951](https://www.rfc-editor.org/rfc/rfc1951.html) 和
[PNG 校验规范](https://www.rfc-editor.org/rfc/rfc2083.html#section-3.4)
实现单流压缩和 CRC。目标是复现旧版 level 6 的字节、分段压缩比和 PNG。
没有引入第三方实现。延迟匹配只保留 32 KiB 历史的索引，每个位置最多查 128 项。
输出受调用方字节上限约束，失败保持原输出。两条路径仍在原来的隔离子进程中执行。

[配置](../../../cmake/NativeDocuments.cmake)把实现和头文件的 SHA-256 小写十六进制
按此顺序用一个冒号拼接，再取 SHA-256，作为 `q4t-deflate-1` 的源码身份。
这是源文件身份。完整程序另取二进制摘要。旧记录保留原编码器身份。
解码 WebP 仍需系统库，文档、可选编解码器和其他工具可能间接引入压缩库。
清除旧 CMake 缓存项前后程序字节相同。最终构建的编译参数不再引用旧变量，
引擎和 Guardian 通过严格直接链接检查。直接链接结果无法覆盖静态或间接依赖。

## 可复核的差分

[普通样本](compare.cpp)固定随机种子 1951，覆盖重复、随机、混合、长距离与块边界。
[窗口样本](window.cpp)跨三次滑动，变化匹配位置、距离、尾长及填充。
仅这两个离线参考程序需要旧系统 zlib 1.3。它们不在任何生产构建目标内。
下面在仓库根目录复核，运行时不需要设备模型。

```sh
src=docs/evidence/native-deflate-20261224
out=.q4t-work/verify-native-deflate
mkdir -p "$out"
id=$(sha256sum src/io/deflate.cpp include/q4t/io/deflate.h | cut -c1-64 | paste -sd: | tr -d '\n' | sha256sum | cut -c1-64)
for test in window compare
do
  clang++-18 -std=c++23 -O2 -Wall -Wextra -Werror -g -Iinclude \
    "-DQ4T_DEFLATE_SOURCE_SHA256=\"$id\"" -fno-omit-frame-pointer \
    -fsanitize=address,undefined -fno-sanitize-recover=all \
    src/io/deflate.cpp "$src/$test.cpp" -lz -o "$out/$test" &&
    "$out/$test" || exit 1
done
python3 -IB "$src/verify.py"
```

[早期记录](attempts.json)保留窗口测试的 15 处差异。若恰有 262 字节可预读，
提前滑动把最远的有效匹配误作空指针。修复后，GCC 14 常规构建与 Clang 18
ASan、UBSan 构建均通过全部 480 例。另 6,000 例共 102,427,434 字节，
压缩结果和 PNG CRC 全部一致。首块分别有 1,602 个原样存储、1,523 个固定码表、
2,875 个动态码表。只对受测版本和样本作结论。
早期 GCC 消毒器的整组和分组运行超时，保留为未通过，不计入上述成功数。
首次构建的重复配置路径已修正。早期精简链接缺共享夹具，改用项目主机目标。
[19 项主机测试](checks.json)包括旧身份读取、像素参考、容量、取消与工作进程回收。

## Thor 业务与回退

三次独立互斥租约各启动一次，监控正常。初版从语音驱动复用的启动参数漏加
`--allow-media`，语音通过，图片按预期被入口拒绝，整轮记录为失败。
随后补验图片与 Chat 成功。发现上述窗口问题后重建。
[最终租约](lease.json)内使用[同一进程](business.json)，启用媒体和 ASR、
对齐模型，单槽，预填充 2048、上下文 8192、输出上限 128。

* 用[词边界验收](../native-wordbreak-20261224/README.md)同一段中文语音请求
  `verbose_json` 和 `segment`。正文 42 字节，独立参考压缩后 53 字节，
  HTTP 分段压缩比与 42/53 相同。
* 复用[原始 WebP 请求](../serve-prepared-source-business-20261116/business.tar.gz)
  中 `business-01/webp-sse.request.json` 的 request 和仓库 lossless.webp。
  严格 JSON 流式返回 multicolor，结束标志唯一，存储查回内容相同。
* 普通 Chat 回答 42，随后就绪正常。退出后端口关闭，CUDA 已用、待结算、
  未知字节为零。主进程采样未发现 libz 映射。采样不覆盖短命子进程。
  设备快照复核相同。没有做吞吐或长稳结论。

从包含本次提交的源码按[构建说明](../../../README.md#build)取用。
需退回旧实现时整组还原本次代码及其身份输入，使用带原系统运行库的版本。
保留现有记录，不改写历史编码器摘要。正式发行仍需完成其余生产依赖、
托管策略迁移和综合发行资格。
