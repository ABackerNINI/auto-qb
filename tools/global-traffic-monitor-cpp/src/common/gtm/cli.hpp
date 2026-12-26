// 命令行骨架: 用法、--build-info、退出码约定。两个 exe 共用。
#pragma once

#include <cstdio>

namespace gtm {

struct BuildInfo;

namespace cli {

// 退出码约定(两个 exe 相同):
//   0  成功
//   1  运行期失败(将来的采集 / 管道 / HTTP 启动失败等)
//   2  用法错误: 没给参数、未知选项、选项组合不合法
inline constexpr int kExitOk = 0;
inline constexpr int kExitFailure = 1;
inline constexpr int kExitUsage = 2;

// product 是对外产品名(也是 --build-info 第一行 name= 的值), 不用 argv[0]。
void print_usage(std::FILE* out, const char* product) noexcept;

// 四行 key=value, 只含 ASCII: name / version / fingerprint / toolchain。
void print_build_info(std::FILE* out, const BuildInfo& info, const char* product) noexcept;

// 解析命令行并执行。骨架阶段只认 --build-info 与 --help。
// out 收正常输出, err 收用法错误时的提示与用法。
int run(int argc, wchar_t* argv[], const char* product, std::FILE* out, std::FILE* err) noexcept;

// 同上, 输出到 stdout / stderr。
int run(int argc, wchar_t* argv[], const char* product) noexcept;

}  // namespace cli
}  // namespace gtm
