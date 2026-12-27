// 命名管道协议帧: 帧边界、版本、长度上限、内网表下发与快照回包。
// 纯逻辑, 不含 Windows 头; 平台层只负责把帧字节读写到管道。
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <span>
#include <string>
#include <vector>

#include "gtm/events.hpp"

namespace gtm {

inline constexpr std::array<std::uint8_t, 4> kPipeMagic{'G', 'T', 'M', 'C'};
inline constexpr std::uint16_t kPipeProtocolVersion = 2;
inline constexpr std::uint32_t kSetLanTablePayloadVersion = 2;
inline constexpr std::size_t kPipeHeaderSize = 16;
inline constexpr std::size_t kMaxPipePayloadBytes = 64 * 1024;
inline constexpr std::size_t kMaxCidrEntries = 256;
inline constexpr std::size_t kMaxCidrTextBytes = 128;
inline constexpr std::size_t kMaxSessionIdBytes = 256;
inline constexpr std::size_t kMaxErrorTextBytes = 1024;

inline constexpr wchar_t kPipeName[] = L"\\\\.\\pipe\\global-traffic-monitor-cpp-collector";
inline constexpr wchar_t kServiceName[] = L"global-traffic-monitor-cpp-collector";
inline constexpr wchar_t kEtwSessionName[] = L"global-traffic-monitor-cpp-collector";

enum class MessageType : std::uint16_t {
    SetLanTable = 1,
    RequestSnapshot = 2,
    Snapshot = 3,
    Error = 4,
    Ack = 5,
};

enum class ErrorCode : std::uint32_t {
    Ok = 0,
    InvalidFrame = 1,
    UnsupportedVersion = 2,
    InvalidCidr = 3,
    TooManyCidrs = 4,
    UnexpectedType = 5,
    InternalError = 6,
};

struct Frame {
    MessageType type = MessageType::RequestSnapshot;
    std::uint32_t request_id = 0;
    std::vector<std::uint8_t> payload;
};

struct FrameResult {
    bool ok = false;
    ErrorCode error = ErrorCode::InvalidFrame;
    std::string message;
    Frame frame{};
};

struct LanTablePayload {
    std::vector<std::string> lan_prefixes;      // 用户追加
    std::vector<std::string> not_lan_prefixes;  // 用户剔除
    // v2 扩展: 三个内网判定配置键与编排层计算的直连前缀, 供热重载生效。
    bool on_link_as_lan = true;
    int on_link_min_prefix_v4 = 8;
    int on_link_min_prefix_v6 = 16;
    bool has_on_link_prefixes = false;
    std::vector<std::string> on_link_prefixes;
};

struct LanTableResult {
    bool ok = false;
    ErrorCode error = ErrorCode::InvalidCidr;
    std::string message;
    LanTablePayload payload{};
};

[[nodiscard]] std::vector<std::uint8_t> encode_frame(MessageType type,
                                                     std::uint32_t request_id,
                                                     std::span<const std::uint8_t> payload);

// 要求整个缓冲区恰好是一帧: 拒绝截断、多余尾字节、非法 magic/版本/超长载荷。
[[nodiscard]] FrameResult decode_frame(std::span<const std::uint8_t> bytes);

[[nodiscard]] std::vector<std::uint8_t> encode_set_lan_table(const LanTablePayload& table);
[[nodiscard]] LanTableResult decode_set_lan_table(std::span<const std::uint8_t> payload);

[[nodiscard]] std::vector<std::uint8_t> encode_request_snapshot();
[[nodiscard]] std::vector<std::uint8_t> encode_ack();
[[nodiscard]] std::vector<std::uint8_t> encode_snapshot(const Snapshot& snapshot);
[[nodiscard]] bool decode_snapshot(std::span<const std::uint8_t> payload, Snapshot& out);

[[nodiscard]] std::vector<std::uint8_t> encode_error(ErrorCode code, std::string_view message);
[[nodiscard]] bool decode_error(std::span<const std::uint8_t> payload, ErrorCode& code, std::string& message);

[[nodiscard]] const char* error_code_name(ErrorCode code) noexcept;

}  // namespace gtm
