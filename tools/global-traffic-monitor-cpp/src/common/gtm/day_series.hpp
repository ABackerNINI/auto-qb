// history_traffic.tsv: 日序列模式版本、固定列头、字节不取整、'-' 表示不可用、原子替换写盘。
// 纯逻辑, 不含 Windows 头。
#pragma once

#include <cstdint>
#include <filesystem>
#include <functional>
#include <map>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace gtm {

inline constexpr int kDaySeriesSchema = 1;
inline constexpr std::string_view kDaySeriesHeader =
    "date\ttotal_up\ttotal_down\twan_up\twan_down\tlan_up\tlan_down\tgap_count\tgap_seconds\tflags";

struct DayRow {
    std::string date;  // YYYY-MM-DD
    std::optional<std::uint64_t> total_up;
    std::optional<std::uint64_t> total_down;
    std::optional<std::uint64_t> wan_up;
    std::optional<std::uint64_t> wan_down;
    std::optional<std::uint64_t> lan_up;
    std::optional<std::uint64_t> lan_down;
    std::uint64_t gap_count = 0;
    double gap_seconds = 0.0;
    bool imported = false;
    bool wan_unavailable = false;
};

struct DaySeriesLoad {
    bool ok = false;
    bool schema_too_new = false;
    int schema = 0;
    std::string error;
    std::vector<std::string> warnings;
};

class DaySeries {
public:
    explicit DaySeries(std::string path) : path_(std::filesystem::path{std::move(path)}) {}
    explicit DaySeries(std::wstring path) : path_(std::filesystem::path{std::move(path)}) {}

    [[nodiscard]] std::string path() const {
        const auto u8 = path_.u8string();
        return {reinterpret_cast<const char*>(u8.data()), u8.size()};
    }
    [[nodiscard]] const std::map<std::string, DayRow, std::greater<std::string>>& rows() const noexcept {
        return rows_;
    }
    [[nodiscard]] DayRow* find(std::string_view date);
    [[nodiscard]] const DayRow* find(std::string_view date) const;
    void upsert(DayRow row);
    [[nodiscard]] std::string render() const;

    // 读取: 缺文件视为空; 高 schema 拒绝(schema_too_new=true); 坏行跳过并留告警。
    [[nodiscard]] DaySeriesLoad load();
    // 原子替换写盘(调用方保证 load 已调用)。
    [[nodiscard]] std::string flush() const;

private:
    std::filesystem::path path_;
    std::map<std::string, DayRow, std::greater<std::string>> rows_;
    // load 遇到高 schema / 列头不匹配时置位, 禁止 flush 覆写未知格式文件。
    bool flush_blocked_ = false;
};

// 落盘节流: 首帧 / 累计增量 >= delta_bytes / 距上次写 >= interval_s。
class FlushPolicy {
public:
    FlushPolicy(std::uint64_t delta_bytes, double interval_s,
                std::function<double()> clock = {})
        : delta_bytes_(delta_bytes), interval_s_(interval_s), clock_(std::move(clock)) {}

    [[nodiscard]] bool due(std::uint64_t day_total) const;
    void mark_flushed(std::uint64_t day_total);
    void reset(std::uint64_t day_total);

private:
    std::uint64_t delta_bytes_;
    double interval_s_;
    std::function<double()> clock_;
    std::optional<std::uint64_t> last_total_;
    std::optional<double> last_at_;
    double now() const;
};

}  // namespace gtm
