#include <cstdint>
#include <string>
#include <vector>

#include "doctest/doctest.h"

#include "gtm/pipe_protocol.hpp"

namespace {

std::vector<std::uint8_t> frame_bytes(const gtm::MessageType type,
                                      const std::uint32_t request_id,
                                      const std::vector<std::uint8_t>& payload) {
    return gtm::encode_frame(type, request_id, payload);
}

}  // namespace

TEST_CASE("frame roundtrip and exact boundary checks") {
    const auto payload = gtm::encode_set_lan_table({{"192.168.0.0/16"}, {"10.0.0.0/8"}});
    const auto frame = frame_bytes(gtm::MessageType::SetLanTable, 42, payload);
    const auto decoded = gtm::decode_frame(frame);
    REQUIRE(decoded.ok);
    CHECK(decoded.frame.type == gtm::MessageType::SetLanTable);
    CHECK(decoded.frame.request_id == 42);
    CHECK(decoded.frame.payload == payload);

    // 截断或尾随字节都判错
    CHECK(gtm::decode_frame(std::vector<std::uint8_t>(frame.begin(), frame.end() - 1)).error ==
          gtm::ErrorCode::InvalidFrame);
    auto trailing = frame;
    trailing.push_back(0);
    CHECK(gtm::decode_frame(trailing).error == gtm::ErrorCode::InvalidFrame);
    CHECK(gtm::decode_frame({}).error == gtm::ErrorCode::InvalidFrame);
    CHECK(gtm::decode_frame(std::vector<std::uint8_t>(gtm::kPipeHeaderSize - 1, 0)).error ==
          gtm::ErrorCode::InvalidFrame);
}

TEST_CASE("malformed frame magic, version, and payload length") {
    auto bad_magic = frame_bytes(gtm::MessageType::RequestSnapshot, 1, {});
    bad_magic[0] = 'X';
    CHECK(gtm::decode_frame(bad_magic).error == gtm::ErrorCode::InvalidFrame);

    auto bad_version = frame_bytes(gtm::MessageType::RequestSnapshot, 1, {});
    bad_version[4] = static_cast<std::uint8_t>(gtm::kPipeProtocolVersion + 1);
    CHECK(gtm::decode_frame(bad_version).error == gtm::ErrorCode::UnsupportedVersion);

    auto huge = frame_bytes(gtm::MessageType::RequestSnapshot, 1, {});
    huge[12] = 0x01;  // payload_length = 65537 > 64 KiB
    CHECK(gtm::decode_frame(huge).error == gtm::ErrorCode::InvalidFrame);

    auto huge_exact = frame_bytes(gtm::MessageType::RequestSnapshot, 1, {});
    const std::uint32_t exact = static_cast<std::uint32_t>(gtm::kMaxPipePayloadBytes + 1);
    for (int i = 0; i < 4; ++i) {
        huge_exact[12 + i] = static_cast<std::uint8_t>((exact >> (8 * i)) & 0xFF);
    }
    CHECK(gtm::decode_frame(huge_exact).error == gtm::ErrorCode::InvalidFrame);
}

TEST_CASE("lan table payload validates CIDR shape and entry count cap") {
    const gtm::LanTablePayload valid{{"10.0.0.0/8", "100.64.0.0/10"}, {"192.168.0.0/16"}};
    const auto payload = gtm::encode_set_lan_table(valid);
    const auto decoded = gtm::decode_set_lan_table(payload);
    REQUIRE(decoded.ok);
    CHECK(decoded.payload.lan_prefixes == valid.lan_prefixes);
    CHECK(decoded.payload.not_lan_prefixes == valid.not_lan_prefixes);

    const auto malformed = gtm::decode_set_lan_table(gtm::encode_set_lan_table(
        {{"10.0.0.0/8", "bad-cidr"}, {"10.0.0.0/99"}}));
    CHECK_FALSE(malformed.ok);
    CHECK(malformed.error == gtm::ErrorCode::InvalidCidr);
    CHECK(malformed.message.find("bad-cidr") != std::string::npos);
    CHECK(malformed.message.find("10.0.0.0/99") != std::string::npos);

    gtm::LanTablePayload too_many;
    for (std::size_t i = 0; i <= gtm::kMaxCidrEntries; ++i) {
        too_many.lan_prefixes.push_back("10.0.0.0/8");
    }
    const auto capped = gtm::decode_set_lan_table(gtm::encode_set_lan_table(too_many));
    CHECK_FALSE(capped.ok);
    CHECK(capped.error == gtm::ErrorCode::TooManyCidrs);

    CHECK(gtm::decode_set_lan_table({}).error == gtm::ErrorCode::InvalidFrame);
    auto trailing = payload;
    trailing.push_back(0x42);
    CHECK(gtm::decode_set_lan_table(trailing).error == gtm::ErrorCode::InvalidFrame);
}

TEST_CASE("protocol boundary: exact CIDR cap, oversized text, snapshot validation and error truncation") {
    gtm::LanTablePayload exact;
    for (std::size_t i = 0; i < gtm::kMaxCidrEntries; ++i) {
        exact.lan_prefixes.push_back("10.0.0.0/8");
    }
    const auto exact_decoded = gtm::decode_set_lan_table(gtm::encode_set_lan_table(exact));
    REQUIRE(exact_decoded.ok);
    CHECK(exact_decoded.payload.lan_prefixes.size() == gtm::kMaxCidrEntries);

    // 单条 CIDR 文本超过 kMaxCidrTextBytes (含长度前缀后手工构造)
    std::vector<std::uint8_t> long_text;
    const auto put_u32 = [&](std::uint32_t value) {
        for (int i = 0; i < 4; ++i) long_text.push_back(static_cast<std::uint8_t>((value >> (8 * i)) & 0xFF));
    };
    put_u32(gtm::kSetLanTablePayloadVersion);  // version=2
    put_u32(1);  // add_count
    put_u32(0);  // exclude_count
    const std::size_t too_long = gtm::kMaxCidrTextBytes + 1;
    long_text.push_back(static_cast<std::uint8_t>(too_long & 0xFF));
    long_text.push_back(static_cast<std::uint8_t>((too_long >> 8) & 0xFF));
    long_text.insert(long_text.end(), too_long, 'a');
    const auto oversized = gtm::decode_set_lan_table(long_text);
    CHECK_FALSE(oversized.ok);
    CHECK(oversized.error == gtm::ErrorCode::InvalidFrame);
    CHECK(oversized.message.find("truncated or too long") != std::string::npos);

    gtm::Snapshot original;
    original.session_id = "boundary-session";
    const auto snap_payload = gtm::encode_snapshot(original);
    auto wrong_version = snap_payload;
    wrong_version[0] = 2;  // protocol_version != kSnapshotProtocolVersion
    gtm::Snapshot restored;
    CHECK_FALSE(gtm::decode_snapshot(wrong_version, restored));

    // 手工构造超长 session_id: 版本 + 10 个 u64 + u16 长度 + 文本
    std::vector<std::uint8_t> long_session;
    for (int i = 0; i < 4; ++i) {
        long_session.push_back(static_cast<std::uint8_t>((gtm::kSnapshotProtocolVersion >> (8 * i)) & 0xFF));
    }
    long_session.insert(long_session.end(), 10 * 8, 0);
    const std::size_t long_id = gtm::kMaxSessionIdBytes + 1;
    long_session.push_back(static_cast<std::uint8_t>(long_id & 0xFF));
    long_session.push_back(static_cast<std::uint8_t>((long_id >> 8) & 0xFF));
    long_session.insert(long_session.end(), long_id, 's');
    CHECK_FALSE(gtm::decode_snapshot(long_session, restored));

    // 恰好 kMaxSessionIdBytes 接受
    long_session.resize(long_session.size() - 1);
    long_session[4 + 80] = static_cast<std::uint8_t>(gtm::kMaxSessionIdBytes & 0xFF);
    long_session[4 + 81] = static_cast<std::uint8_t>((gtm::kMaxSessionIdBytes >> 8) & 0xFF);
    REQUIRE(gtm::decode_snapshot(long_session, restored));
    CHECK(restored.session_id.size() == gtm::kMaxSessionIdBytes);

    const std::string long_message(gtm::kMaxErrorTextBytes + 200, 'E');
    const auto truncated = gtm::encode_error(gtm::ErrorCode::InternalError, long_message);
    gtm::ErrorCode code = gtm::ErrorCode::Ok;
    std::string message;
    REQUIRE(gtm::decode_error(truncated, code, message));
    CHECK(code == gtm::ErrorCode::InternalError);
    CHECK(message.size() == gtm::kMaxErrorTextBytes);
    CHECK(message == long_message.substr(0, gtm::kMaxErrorTextBytes));
}

TEST_CASE("snapshot and error payload roundtrip") {
    gtm::Snapshot original;
    original.session_id = "session-abc-123";
    original.service_start_epoch_s = 1700000000;
    original.lan_up_bytes = 11;
    original.lan_down_bytes = 22;
    original.wan_up_bytes = 33;
    original.wan_down_bytes = 44;
    original.event_count = 55;
    original.events_lost = 1;
    original.buffers_lost = 2;
    original.parse_failures = 3;
    original.loopback_skipped_events = 4;
    const auto payload = gtm::encode_snapshot(original);
    gtm::Snapshot restored;
    REQUIRE(gtm::decode_snapshot(payload, restored));
    CHECK(restored.protocol_version == original.protocol_version);
    CHECK(restored.session_id == original.session_id);
    CHECK(restored.service_start_epoch_s == original.service_start_epoch_s);
    CHECK(restored.lan_up_bytes == 11);
    CHECK(restored.lan_down_bytes == 22);
    CHECK(restored.wan_up_bytes == 33);
    CHECK(restored.wan_down_bytes == 44);
    CHECK(restored.event_count == 55);
    CHECK(restored.events_lost == 1);
    CHECK(restored.buffers_lost == 2);
    CHECK(restored.parse_failures == 3);
    CHECK(restored.loopback_skipped_events == 4);
    CHECK_FALSE(gtm::decode_snapshot(std::vector<std::uint8_t>(payload.begin(), payload.end() - 1), restored));

    const auto error_payload = gtm::encode_error(gtm::ErrorCode::InvalidCidr, "bad CIDR");
    gtm::ErrorCode code = gtm::ErrorCode::Ok;
    std::string message;
    REQUIRE(gtm::decode_error(error_payload, code, message));
    CHECK(code == gtm::ErrorCode::InvalidCidr);
    CHECK(message == "bad CIDR");
    CHECK(std::string(gtm::error_code_name(code)) == "invalid_cidr");
    CHECK_FALSE(gtm::decode_error({}, code, message));
}

TEST_CASE("lan table v2 payload carries on-link options and computed prefixes") {
    gtm::LanTablePayload payload;
    payload.lan_prefixes = {"10.0.0.0/8"};
    payload.not_lan_prefixes = {"192.168.1.0/24"};
    payload.on_link_as_lan = false;
    payload.on_link_min_prefix_v4 = 16;
    payload.on_link_min_prefix_v6 = 48;
    payload.has_on_link_prefixes = true;
    payload.on_link_prefixes = {"172.16.0.0/12", "2409:8a63::/48"};

    const auto encoded = gtm::encode_set_lan_table(payload);
    const auto decoded = gtm::decode_set_lan_table(encoded);
    REQUIRE(decoded.ok);
    CHECK(decoded.payload.lan_prefixes == payload.lan_prefixes);
    CHECK(decoded.payload.not_lan_prefixes == payload.not_lan_prefixes);
    CHECK(decoded.payload.on_link_as_lan == false);
    CHECK(decoded.payload.on_link_min_prefix_v4 == 16);
    CHECK(decoded.payload.on_link_min_prefix_v6 == 48);
    CHECK(decoded.payload.has_on_link_prefixes);
    CHECK(decoded.payload.on_link_prefixes == payload.on_link_prefixes);

    auto bad_version = encoded;
    bad_version[0] = 1;
    CHECK(gtm::decode_set_lan_table(bad_version).error == gtm::ErrorCode::InvalidFrame);
    auto bad_prefix = gtm::encode_set_lan_table(payload);
    bad_prefix.back() = 'X';
    CHECK(gtm::decode_set_lan_table(bad_prefix).error == gtm::ErrorCode::InvalidCidr);
}

TEST_CASE("v3 auth handshake frames encode and decode with exact payload boundaries") {
    CHECK(gtm::kPipeProtocolVersion == 3);
    std::vector<std::uint8_t> client_nonce(gtm::kPipeAuthNonceBytes, 0x11);
    std::vector<std::uint8_t> server_nonce(gtm::kPipeAuthNonceBytes, 0x22);
    std::vector<std::uint8_t> server_mac(gtm::kPipeAuthMacBytes, 0x33);
    std::vector<std::uint8_t> client_mac(gtm::kPipeAuthMacBytes, 0x44);

    const auto hello = gtm::encode_frame(gtm::MessageType::AuthHello, 7,
                                         gtm::encode_auth_hello(client_nonce));
    const auto hello_decoded = gtm::decode_frame(hello);
    REQUIRE(hello_decoded.ok);
    CHECK(hello_decoded.frame.type == gtm::MessageType::AuthHello);
    std::array<std::uint8_t, gtm::kPipeAuthNonceBytes> got_client_nonce{};
    REQUIRE(gtm::decode_auth_hello(hello_decoded.frame.payload, got_client_nonce));
    CHECK(std::vector<std::uint8_t>(got_client_nonce.begin(), got_client_nonce.end()) == client_nonce);
    CHECK_FALSE(gtm::decode_auth_hello(std::vector<std::uint8_t>(gtm::kPipeAuthNonceBytes - 1, 0),
                                       got_client_nonce));

    const auto challenge = gtm::encode_frame(gtm::MessageType::AuthChallenge, 7,
                                             gtm::encode_auth_challenge(server_nonce, server_mac));
    const auto challenge_decoded = gtm::decode_frame(challenge);
    REQUIRE(challenge_decoded.ok);
    CHECK(challenge_decoded.frame.type == gtm::MessageType::AuthChallenge);
    std::array<std::uint8_t, gtm::kPipeAuthNonceBytes> got_server_nonce{};
    std::array<std::uint8_t, gtm::kPipeAuthMacBytes> got_server_mac{};
    REQUIRE(gtm::decode_auth_challenge(challenge_decoded.frame.payload, got_server_nonce,
                                       got_server_mac));
    CHECK(std::vector<std::uint8_t>(got_server_nonce.begin(), got_server_nonce.end()) == server_nonce);
    CHECK(std::vector<std::uint8_t>(got_server_mac.begin(), got_server_mac.end()) == server_mac);
    auto short_challenge = challenge_decoded.frame.payload;
    short_challenge.pop_back();
    CHECK_FALSE(gtm::decode_auth_challenge(short_challenge, got_server_nonce, got_server_mac));

    const auto proof = gtm::encode_frame(gtm::MessageType::AuthProof, 7,
                                         gtm::encode_auth_proof(client_mac));
    const auto proof_decoded = gtm::decode_frame(proof);
    REQUIRE(proof_decoded.ok);
    CHECK(proof_decoded.frame.type == gtm::MessageType::AuthProof);
    std::array<std::uint8_t, gtm::kPipeAuthMacBytes> got_client_mac{};
    REQUIRE(gtm::decode_auth_proof(proof_decoded.frame.payload, got_client_mac));
    CHECK(std::vector<std::uint8_t>(got_client_mac.begin(), got_client_mac.end()) == client_mac);
    CHECK_FALSE(gtm::decode_auth_proof(std::vector<std::uint8_t>(gtm::kPipeAuthMacBytes + 1, 0),
                                       got_client_mac));
    CHECK(std::string(gtm::error_code_name(gtm::ErrorCode::AuthenticationFailed)) ==
          "authentication_failed");
}
