// 时间 / 大小 / 速率复合串的解析与回显单点(镜像 GTM units.py)。
// 纯逻辑, 不含 Windows 头。大小与速率只认二进制阶梯 B/KiB/MiB/GiB/TiB, 十进制 MB 一律拒绝。
#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace gtm::units {

// 时间复合串 -> 秒。裸数值按秒兼容(旧盘形态); 非法串/非有限/负数返回 nullopt。
[[nodiscard]] std::optional<double> parse_duration(std::string_view text);

// 大小复合串 -> 字节。裸数值按字节兼容; 非二进制单位与小数字节拒绝。
[[nodiscard]] std::optional<std::uint64_t> parse_size(std::string_view text);

// 速率复合串 -> B/s。裸数值与缺 /s 一律拒绝。
[[nodiscard]] std::optional<std::uint64_t> parse_speed(std::string_view text);

[[nodiscard]] std::string format_duration(double seconds);
[[nodiscard]] std::string format_size(std::uint64_t bytes);
[[nodiscard]] std::string format_speed(std::uint64_t bps);

}  // namespace gtm::units
