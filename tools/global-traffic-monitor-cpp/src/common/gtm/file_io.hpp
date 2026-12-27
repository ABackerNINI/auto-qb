// 原子写盘与本地日期时间辅助(纯 C++20, 不含 Windows 头)。
#pragma once

#include <chrono>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <system_error>

namespace gtm {

// 同目录临时文件 -> 刷盘 -> 原子替换(读者只见旧内容或新内容)。
// 返回 error_code; 文件被读者短暂持句柄时有限次退避重试。
[[nodiscard]] std::error_code atomic_write_text(std::string_view path, std::string_view text);
[[nodiscard]] std::error_code atomic_write_text(std::wstring_view path, std::string_view text);

// 与 atomic_write_text 同语义, 但临时文件以当前用户/管理员专属非继承 DACL 创建,
// 供 monitor.token、state.json 等含凭据或状态的敏感文件使用。
[[nodiscard]] std::error_code atomic_write_text_private(std::wstring_view path, std::string_view text);

// 本地日历日(YYYY-MM-DD), 由调用方注入的时钟取得。
[[nodiscard]] std::string format_local_date(std::chrono::system_clock::time_point tp);

// ISO 8601 本地时间(秒精度, 带时区偏移), 供 endpoint.json started_at。
[[nodiscard]] std::string format_local_iso(std::chrono::system_clock::time_point tp);

// 严格解析 YYYY-MM-DD, 返回自纪元起的日序号(用于比较日界前进/回跳); 非法返回 nullopt。
[[nodiscard]] std::optional<std::int64_t> parse_date_ordinal(std::string_view text);

}  // namespace gtm
