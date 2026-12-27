// 路径解析(默认 %LOCALAPPDATA%/global-traffic-monitor-cpp/, --data-dir 与环境变量覆盖)与文件日志。
#include "gtm/orch_platform.hpp"

#include <array>
#include <chrono>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
#include <string>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include "gtm/file_io.hpp"

namespace gtm::orch {
namespace {

namespace fs = std::filesystem;

std::wstring env_wide(const wchar_t* name) {
    const DWORD size = ::GetEnvironmentVariableW(name, nullptr, 0);
    if (size == 0) {
        return {};
    }
    std::wstring out(size, L'\0');
    const DWORD got = ::GetEnvironmentVariableW(name, out.data(), size);
    out.resize(got > 0 ? got - 1 : 0);
    return out;
}

std::wstring local_app_data() {
    const auto local = env_wide(L"LOCALAPPDATA");
    if (!local.empty()) {
        return local;
    }
    const auto home = env_wide(L"USERPROFILE");
    return home.empty() ? fs::temp_directory_path().wstring() : (fs::path(home) / L"AppData" / L"Local").wstring();
}

class FileLogger final : public ILogger {
public:
    explicit FileLogger(std::wstring path) : path_(std::move(path)) {}

    void log(const std::string& level, const std::string& message) override {
        std::lock_guard<std::mutex> lock(mutex_);
        std::error_code ec;
        if (fs::exists(path_, ec) && fs::file_size(path_, ec) > 4ULL * 1024 * 1024) {
            fs::rename(path_, path_ + L".old", ec);
        }
        std::ofstream out(path_, std::ios::app | std::ios::binary);
        if (!out.is_open()) {
            return;
        }
        const auto now = std::chrono::system_clock::now();
        out << format_local_iso(now) << " " << level << " " << message << "\n";
    }

private:
    std::wstring path_;
    std::mutex mutex_;
};

}  // namespace

OrchestratorPaths resolve_paths(const std::wstring& data_dir_override) {
    OrchestratorPaths paths;
    paths.pointer_dir = env_wide(L"GLOBAL_TRAFFIC_MONITOR_CPP_POINTER_DIR");
    if (paths.pointer_dir.empty()) {
        paths.pointer_dir = (fs::path(local_app_data()) / kPointerDirName).wstring();
    }
    const auto env_data = env_wide(L"GLOBAL_TRAFFIC_MONITOR_CPP_DATA_DIR");
    paths.data_dir = !data_dir_override.empty() ? data_dir_override
                     : !env_data.empty() ? env_data
                                         : (fs::path(paths.pointer_dir) / L"data").wstring();
    std::error_code ec;
    fs::create_directories(paths.data_dir, ec);
    fs::create_directories(paths.pointer_dir, ec);
    paths.endpoint_file = (fs::path(paths.pointer_dir) / kEndpointFileName).wstring();
    paths.lock_file = (fs::path(paths.pointer_dir) / kInstanceLockFileName).wstring();
    paths.log_file = (fs::path(paths.data_dir) / L"gtm-cpp.log").wstring();

    std::array<wchar_t, MAX_PATH> module{};
    const DWORD len = ::GetModuleFileNameW(nullptr, module.data(), static_cast<DWORD>(module.size()));
    paths.exe_path.assign(module.data(), len > 0 ? len : 0);
    return paths;
}

std::unique_ptr<ILogger> make_file_logger(std::wstring path) {
    return std::make_unique<FileLogger>(std::move(path));
}

}  // namespace gtm::orch
