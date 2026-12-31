#include "gtm/pipe_protocol.hpp"

#include <algorithm>
#include <cstring>

namespace gtm {
namespace {

void put_u8(std::vector<std::uint8_t>& out, const std::uint8_t value) {
    out.push_back(value);
}

void put_u16(std::vector<std::uint8_t>& out, const std::uint16_t value) {
    out.push_back(static_cast<std::uint8_t>(value & 0xFF));
    out.push_back(static_cast<std::uint8_t>((value >> 8) & 0xFF));
}

void put_u32(std::vector<std::uint8_t>& out, const std::uint32_t value) {
    for (int i = 0; i < 4; ++i) {
        out.push_back(static_cast<std::uint8_t>((value >> (8 * i)) & 0xFF));
    }
}

void put_u64(std::vector<std::uint8_t>& out, const std::uint64_t value) {
    for (int i = 0; i < 8; ++i) {
        out.push_back(static_cast<std::uint8_t>((value >> (8 * i)) & 0xFF));
    }
}

void put_text(std::vector<std::uint8_t>& out, const std::string_view text) {
    put_u16(out, static_cast<std::uint16_t>(text.size()));
    out.insert(out.end(), text.begin(), text.end());
}

class Reader {
public:
    explicit Reader(std::span<const std::uint8_t> bytes) : bytes_(bytes) {}

    [[nodiscard]] bool get_u8(std::uint8_t& out) noexcept {
        if (bytes_.size() - pos_ < 1) {
            return false;
        }
        out = bytes_[pos_++];
        return true;
    }

    [[nodiscard]] bool get_u16(std::uint16_t& out) noexcept {
        if (bytes_.size() - pos_ < 2) {
            return false;
        }
        out = static_cast<std::uint16_t>(bytes_[pos_] | (bytes_[pos_ + 1] << 8));
        pos_ += 2;
        return true;
    }

    [[nodiscard]] bool get_u32(std::uint32_t& out) noexcept {
        if (bytes_.size() - pos_ < 4) {
            return false;
        }
        std::uint32_t value = 0;
        for (int i = 0; i < 4; ++i) {
            value |= static_cast<std::uint32_t>(bytes_[pos_ + static_cast<std::size_t>(i)]) << (8 * i);
        }
        pos_ += 4;
        out = value;
        return true;
    }

    [[nodiscard]] bool get_u64(std::uint64_t& out) noexcept {
        if (bytes_.size() - pos_ < 8) {
            return false;
        }
        std::uint64_t value = 0;
        for (int i = 0; i < 8; ++i) {
            value |= static_cast<std::uint64_t>(bytes_[pos_ + static_cast<std::size_t>(i)]) << (8 * i);
        }
        pos_ += 8;
        out = value;
        return true;
    }

    [[nodiscard]] bool get_text(std::string& out, const std::size_t max_len) {
        std::uint16_t length = 0;
        if (!get_u16(length) || length > max_len || bytes_.size() - pos_ < length) {
            return false;
        }
        out.assign(reinterpret_cast<const char*>(bytes_.data() + pos_), length);
        pos_ += length;
        return true;
    }

    [[nodiscard]] bool at_end() const noexcept { return pos_ == bytes_.size(); }

private:
    std::span<const std::uint8_t> bytes_;
    std::size_t pos_ = 0;
};

FrameResult fail(const ErrorCode code, const char* message) {
    return FrameResult{false, code, message, {}};
}

}  // namespace

std::vector<std::uint8_t> encode_frame(const MessageType type,
                                        const std::uint32_t request_id,
                                        const std::span<const std::uint8_t> payload) {
    std::vector<std::uint8_t> out;
    out.reserve(kPipeHeaderSize + payload.size());
    out.insert(out.end(), kPipeMagic.begin(), kPipeMagic.end());
    put_u16(out, kPipeProtocolVersion);
    put_u16(out, static_cast<std::uint16_t>(type));
    put_u32(out, request_id);
    put_u32(out, static_cast<std::uint32_t>(payload.size()));
    out.insert(out.end(), payload.begin(), payload.end());
    return out;
}

FrameResult decode_frame(const std::span<const std::uint8_t> bytes) {
    if (bytes.size() < kPipeHeaderSize) {
        return fail(ErrorCode::InvalidFrame, "frame shorter than header");
    }
    if (!std::equal(kPipeMagic.begin(), kPipeMagic.end(), bytes.begin())) {
        return fail(ErrorCode::InvalidFrame, "frame magic mismatch");
    }
    Reader reader(bytes.subspan(4));
    std::uint16_t version = 0;
    std::uint16_t type = 0;
    std::uint32_t request_id = 0;
    std::uint32_t payload_length = 0;
    if (!reader.get_u16(version) || !reader.get_u16(type) ||
        !reader.get_u32(request_id) || !reader.get_u32(payload_length)) {
        return fail(ErrorCode::InvalidFrame, "frame header decode failed");
    }
    if (version != kPipeProtocolVersion) {
        return fail(ErrorCode::UnsupportedVersion, "unsupported pipe protocol version");
    }
    if (payload_length > kMaxPipePayloadBytes) {
        return fail(ErrorCode::InvalidFrame, "frame payload exceeds limit");
    }
    if (bytes.size() != kPipeHeaderSize + payload_length) {
        return fail(ErrorCode::InvalidFrame, "frame boundary mismatch");
    }
    Frame frame{};
    frame.type = static_cast<MessageType>(type);
    frame.request_id = request_id;
    frame.payload.assign(bytes.begin() + static_cast<std::ptrdiff_t>(kPipeHeaderSize), bytes.end());
    return FrameResult{true, ErrorCode::Ok, {}, std::move(frame)};
}

std::vector<std::uint8_t> encode_set_lan_table(const LanTablePayload& table) {
    std::vector<std::uint8_t> out;
    put_u32(out, kSetLanTablePayloadVersion);
    put_u32(out, static_cast<std::uint32_t>(table.lan_prefixes.size()));
    put_u32(out, static_cast<std::uint32_t>(table.not_lan_prefixes.size()));
    for (const std::string& text : table.lan_prefixes) {
        put_text(out, text);
    }
    for (const std::string& text : table.not_lan_prefixes) {
        put_text(out, text);
    }
    put_u8(out, table.on_link_as_lan ? 1 : 0);
    put_u16(out, static_cast<std::uint16_t>(table.on_link_min_prefix_v4));
    put_u16(out, static_cast<std::uint16_t>(table.on_link_min_prefix_v6));
    put_u8(out, table.has_on_link_prefixes ? 1 : 0);
    put_u32(out, static_cast<std::uint32_t>(table.on_link_prefixes.size()));
    for (const std::string& text : table.on_link_prefixes) {
        put_text(out, text);
    }
    return out;
}

LanTableResult decode_set_lan_table(const std::span<const std::uint8_t> payload) {
    Reader reader(payload);
    std::uint32_t version = 0;
    std::uint32_t add_count = 0;
    std::uint32_t exclude_count = 0;
    if (!reader.get_u32(version) || version != kSetLanTablePayloadVersion) {
        return LanTableResult{false, ErrorCode::InvalidFrame, "unsupported lan table payload version", {}};
    }
    if (!reader.get_u32(add_count) || !reader.get_u32(exclude_count)) {
        return LanTableResult{false, ErrorCode::InvalidFrame, "invalid lan table header", {}};
    }
    const std::uint64_t total = static_cast<std::uint64_t>(add_count) + exclude_count;
    if (total > kMaxCidrEntries) {
        return LanTableResult{false, ErrorCode::TooManyCidrs,
                              "lan table entry count exceeds limit (" + std::to_string(total) + " > " +
                                  std::to_string(kMaxCidrEntries) + ")",
                              {}};
    }
    LanTablePayload out;
    out.lan_prefixes.reserve(add_count);
    out.not_lan_prefixes.reserve(exclude_count);
    std::string message;
    auto read_cidrs = [&](std::uint32_t count, std::vector<std::string>& dest) {
        for (std::uint32_t i = 0; i < count; ++i) {
            std::string text;
            if (!reader.get_text(text, kMaxCidrTextBytes)) {
                return false;
            }
            if (!is_valid_cidr(text)) {
                if (!message.empty()) {
                    message += "; ";
                }
                message += "invalid CIDR: " + text;
            }
            dest.push_back(std::move(text));
        }
        return true;
    };
    if (!read_cidrs(add_count, out.lan_prefixes) || !read_cidrs(exclude_count, out.not_lan_prefixes)) {
        return LanTableResult{false, ErrorCode::InvalidFrame, "lan table text truncated or too long", {}};
    }
    std::uint8_t as_lan = 0;
    std::uint16_t min_v4 = 8;
    std::uint16_t min_v6 = 16;
    std::uint8_t has_on_link = 0;
    std::uint32_t on_link_count = 0;
    if (!reader.get_u8(as_lan) || !reader.get_u16(min_v4) || !reader.get_u16(min_v6) ||
        !reader.get_u8(has_on_link) || !reader.get_u32(on_link_count)) {
        return LanTableResult{false, ErrorCode::InvalidFrame, "lan table options truncated", {}};
    }
    if (min_v4 > 32 || min_v6 > 128 || on_link_count > kMaxCidrEntries || has_on_link > 1 || as_lan > 1) {
        return LanTableResult{false, ErrorCode::InvalidFrame, "lan table options out of range", {}};
    }
    out.on_link_as_lan = as_lan != 0;
    out.on_link_min_prefix_v4 = min_v4;
    out.on_link_min_prefix_v6 = min_v6;
    out.has_on_link_prefixes = has_on_link != 0;
    out.on_link_prefixes.reserve(on_link_count);
    if (!read_cidrs(on_link_count, out.on_link_prefixes)) {
        return LanTableResult{false, ErrorCode::InvalidFrame, "lan table text truncated or too long", {}};
    }
    if (!reader.at_end()) {
        return LanTableResult{false, ErrorCode::InvalidFrame, "trailing bytes in lan table payload", {}};
    }
    if (!message.empty()) {
        return LanTableResult{false, ErrorCode::InvalidCidr, std::move(message), {}};
    }
    return LanTableResult{true, ErrorCode::Ok, {}, std::move(out)};
}

std::vector<std::uint8_t> encode_request_snapshot() {
    return {};
}

std::vector<std::uint8_t> encode_ack() {
    return {};
}

std::vector<std::uint8_t> encode_snapshot(const Snapshot& snapshot) {
    std::vector<std::uint8_t> out;
    out.reserve(128);
    put_u32(out, snapshot.protocol_version);
    put_u64(out, snapshot.service_start_epoch_s);
    put_u64(out, snapshot.lan_up_bytes);
    put_u64(out, snapshot.lan_down_bytes);
    put_u64(out, snapshot.wan_up_bytes);
    put_u64(out, snapshot.wan_down_bytes);
    put_u64(out, snapshot.event_count);
    put_u64(out, snapshot.events_lost);
    put_u64(out, snapshot.buffers_lost);
    put_u64(out, snapshot.parse_failures);
    put_u64(out, snapshot.loopback_skipped_events);
    put_text(out, snapshot.session_id);
    return out;
}

bool decode_snapshot(const std::span<const std::uint8_t> payload, Snapshot& out) {
    Reader reader(payload);
    Snapshot result;
    if (!reader.get_u32(result.protocol_version) || result.protocol_version != kSnapshotProtocolVersion) {
        return false;
    }
    if (!reader.get_u64(result.service_start_epoch_s) ||
        !reader.get_u64(result.lan_up_bytes) || !reader.get_u64(result.lan_down_bytes) ||
        !reader.get_u64(result.wan_up_bytes) || !reader.get_u64(result.wan_down_bytes) ||
        !reader.get_u64(result.event_count) || !reader.get_u64(result.events_lost) ||
        !reader.get_u64(result.buffers_lost) || !reader.get_u64(result.parse_failures) ||
        !reader.get_u64(result.loopback_skipped_events) ||
        !reader.get_text(result.session_id, kMaxSessionIdBytes) || !reader.at_end()) {
        return false;
    }
    out = std::move(result);
    return true;
}

std::vector<std::uint8_t> encode_error(const ErrorCode code, const std::string_view message) {
    std::vector<std::uint8_t> out;
    put_u32(out, static_cast<std::uint32_t>(code));
    put_text(out, message.substr(0, std::min(message.size(), kMaxErrorTextBytes)));
    return out;
}

bool decode_error(const std::span<const std::uint8_t> payload, ErrorCode& code, std::string& message) {
    Reader reader(payload);
    std::uint32_t raw = 0;
    std::string text;
    if (!reader.get_u32(raw) || !reader.get_text(text, kMaxErrorTextBytes) || !reader.at_end()) {
        return false;
    }
    code = static_cast<ErrorCode>(raw);
    message = std::move(text);
    return true;
}

std::vector<std::uint8_t> encode_auth_hello(const std::span<const std::uint8_t> client_nonce) {
    return std::vector<std::uint8_t>(client_nonce.begin(), client_nonce.end());
}

bool decode_auth_hello(const std::span<const std::uint8_t> payload,
                       std::array<std::uint8_t, kPipeAuthNonceBytes>& client_nonce) {
    if (payload.size() != kPipeAuthNonceBytes) {
        return false;
    }
    std::copy(payload.begin(), payload.end(), client_nonce.begin());
    return true;
}

std::vector<std::uint8_t> encode_auth_challenge(const std::span<const std::uint8_t> server_nonce,
                                                const std::span<const std::uint8_t> server_mac) {
    std::vector<std::uint8_t> out;
    out.reserve(kPipeAuthNonceBytes + kPipeAuthMacBytes);
    out.insert(out.end(), server_nonce.begin(), server_nonce.end());
    out.insert(out.end(), server_mac.begin(), server_mac.end());
    return out;
}

bool decode_auth_challenge(const std::span<const std::uint8_t> payload,
                           std::array<std::uint8_t, kPipeAuthNonceBytes>& server_nonce,
                           std::array<std::uint8_t, kPipeAuthMacBytes>& server_mac) {
    if (payload.size() != kPipeAuthNonceBytes + kPipeAuthMacBytes) {
        return false;
    }
    std::copy(payload.begin(), payload.begin() + static_cast<std::ptrdiff_t>(kPipeAuthNonceBytes),
              server_nonce.begin());
    std::copy(payload.begin() + static_cast<std::ptrdiff_t>(kPipeAuthNonceBytes), payload.end(),
              server_mac.begin());
    return true;
}

std::vector<std::uint8_t> encode_auth_proof(const std::span<const std::uint8_t> client_mac) {
    return std::vector<std::uint8_t>(client_mac.begin(), client_mac.end());
}

bool decode_auth_proof(const std::span<const std::uint8_t> payload,
                       std::array<std::uint8_t, kPipeAuthMacBytes>& client_mac) {
    if (payload.size() != kPipeAuthMacBytes) {
        return false;
    }
    std::copy(payload.begin(), payload.end(), client_mac.begin());
    return true;
}

const char* error_code_name(const ErrorCode code) noexcept {
    switch (code) {
    case ErrorCode::Ok:
        return "ok";
    case ErrorCode::InvalidFrame:
        return "invalid_frame";
    case ErrorCode::UnsupportedVersion:
        return "unsupported_version";
    case ErrorCode::InvalidCidr:
        return "invalid_cidr";
    case ErrorCode::TooManyCidrs:
        return "too_many_cidrs";
    case ErrorCode::UnexpectedType:
        return "unexpected_type";
    case ErrorCode::InternalError:
        return "internal_error";
    case ErrorCode::AuthenticationFailed:
        return "authentication_failed";
    }
    return "unknown";
}

}  // namespace gtm
