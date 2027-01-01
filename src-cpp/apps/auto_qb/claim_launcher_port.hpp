#pragma once

#include <functional>
#include <string>

#include "web_routes.hpp"

namespace auto_qb::app {

// 真实 claim 启动器端口(对齐 Python agent.resolve_claim_target / run_claim):
//
// - resolve_claim: tool_exe 同目录 -> tool_dir; 命中平台启动器(Windows claim.cmd /
//   POSIX claim.sh)且为规则文件才回路径, 否则空串(旧安装缺 claim 入口)。
// - run: 30s 有界前台执行, 合并捕获 stdout/stderr; 退出码 0 = 已重登记, 非 0 / 超时 /
//   起不来 = ok=false, 人读输出原样转述, 调用方不解释。
//
// spawner 空 = 平台真实执行(Windows cmd.exe /d /s /c, POSIX /bin/sh); 测试可注入替身,
// 不在单测里真弹窗/真起外部进程。
class LocalClaimLauncherPort final : public ClaimLauncherPort {
public:
    using Spawner = std::function<ClaimLaunchResult(const std::string& launcher)>;

    explicit LocalClaimLauncherPort(Spawner spawner = {});

    std::string resolve_claim(const std::string& tool_exe, const std::string& tool_dir) const override;
    ClaimLaunchResult run(const std::string& launcher_path) override;

private:
    Spawner spawner_;
};

// 平台真实有界前台执行(可单测复用): 30s 超时, 合并 stdout/stderr, 超时杀进程。
ClaimLaunchResult run_claim_process(const std::string& launcher_path);

}  // namespace auto_qb::app
