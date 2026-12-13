// Standalone ETW LAN/WAN bucket sampler for Microsoft-Windows-Kernel-Network.
// Not integrated with auto-qb. Build with CMake + VS Build Tools + Windows SDK.

#include "krabs/krabs.hpp"

#include <windows.h>
#include <evntrace.h>
#include <evntcons.h>
#include <iphlpapi.h>
#include <netioapi.h>
#include <psapi.h>
#include <ws2tcpip.h>

#include <algorithm>
#include <array>
#include <cctype>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <ctime>
#include <cwchar>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <optional>
#include <regex>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <system_error>
#include <thread>
#include <vector>

namespace {

std::atomic<bool> g_stop{false};

BOOL WINAPI console_ctrl_handler(DWORD ctrl_type)
{
    if (ctrl_type == CTRL_C_EVENT || ctrl_type == CTRL_BREAK_EVENT) {
        g_stop.store(true, std::memory_order_relaxed);
        return TRUE;
    }
    return FALSE;
}

void warn(const std::string& message)
{
    std::cerr << "WARN: " << message << "\n";
}

std::string wide_to_utf8(const std::wstring& input)
{
    if (input.empty()) {
        return {};
    }
    const int size = ::WideCharToMultiByte(
        CP_UTF8, 0, input.data(), static_cast<int>(input.size()),
        nullptr, 0, nullptr, nullptr);
    if (size <= 0) {
        throw std::runtime_error("WideCharToMultiByte size query failed");
    }
    std::string output(static_cast<size_t>(size), '\0');
    const int written = ::WideCharToMultiByte(
        CP_UTF8, 0, input.data(), static_cast<int>(input.size()),
        output.data(), size, nullptr, nullptr);
    if (written != size) {
        throw std::runtime_error("WideCharToMultiByte conversion failed");
    }
    return output;
}

std::string trim(std::string value)
{
    const auto is_space = [](unsigned char c) { return std::isspace(c) != 0; };
    while (!value.empty() && is_space(static_cast<unsigned char>(value.front()))) {
        value.erase(value.begin());
    }
    while (!value.empty() && is_space(static_cast<unsigned char>(value.back()))) {
        value.pop_back();
    }
    return value;
}

std::vector<std::string> split_csv(const std::string& value)
{
    std::vector<std::string> parts;
    size_t start = 0;
    while (true) {
        const size_t comma = value.find(',', start);
        parts.push_back(trim(value.substr(start, comma == std::string::npos ? std::string::npos : comma - start)));
        if (comma == std::string::npos) {
            break;
        }
        start = comma + 1;
    }
    return parts;
}

uint64_t parse_u64(const std::string& text, const std::string& name, uint64_t max_value)
{
    size_t used = 0;
    const uint64_t value = std::stoull(text, &used, 10);
    if (used != text.size() || value > max_value) {
        throw std::runtime_error("Invalid value for " + name + ": " + text);
    }
    return value;
}

struct Cidr {
    bool is_ipv6 = false;
    int prefix = 0;
    std::array<uint8_t, 16> bytes{};

    bool matches(const krabs::ip_address& address) const
    {
        if (address.is_ipv6 != is_ipv6) {
            return false;
        }
        const uint8_t* actual = nullptr;
        size_t actual_len = 0;
        int max_prefix = 0;
        if (is_ipv6) {
            actual = reinterpret_cast<const uint8_t*>(address.v6);
            actual_len = 16;
            max_prefix = 128;
        } else {
            actual = reinterpret_cast<const uint8_t*>(&address.v4);
            actual_len = 4;
            max_prefix = 32;
        }
        if (prefix < 0 || prefix > max_prefix || actual_len > bytes.size()) {
            return false;
        }
        const int whole = prefix / 8;
        const int remaining = prefix % 8;
        if (whole > 0 && std::memcmp(actual, bytes.data(), static_cast<size_t>(whole)) != 0) {
            return false;
        }
        if (remaining == 0) {
            return true;
        }
        const uint8_t mask = static_cast<uint8_t>(0xFFu << (8 - remaining));
        return ((actual[whole] ^ bytes[static_cast<size_t>(whole)]) & mask) == 0;
    }
};

Cidr parse_cidr(const std::string& raw)
{
    const std::string value = trim(raw);
    if (value.empty()) {
        throw std::runtime_error("Empty CIDR prefix");
    }
    const size_t slash = value.find('/');
    const std::string address_text = slash == std::string::npos ? value : value.substr(0, slash);
    Cidr result;

    if (address_text.find(':') != std::string::npos) {
        result.is_ipv6 = true;
        result.prefix = 128;
        if (::InetPtonA(AF_INET6, address_text.c_str(), result.bytes.data()) != 1) {
            throw std::runtime_error("Invalid IPv6 address in CIDR: " + value);
        }
    } else {
        result.is_ipv6 = false;
        result.prefix = 32;
        IN_ADDR addr{};
        if (::InetPtonA(AF_INET, address_text.c_str(), &addr) != 1) {
            throw std::runtime_error("Invalid IPv4 address in CIDR: " + value);
        }
        std::memcpy(result.bytes.data(), &addr, 4);
    }

    if (slash != std::string::npos) {
        const std::string prefix_text = trim(value.substr(slash + 1));
        if (prefix_text.empty()) {
            throw std::runtime_error("Empty CIDR prefix length: " + value);
        }
        result.prefix = static_cast<int>(parse_u64(prefix_text, "CIDR prefix", 128));
        const int max_prefix = result.is_ipv6 ? 128 : 32;
        if (result.prefix > max_prefix) {
            throw std::runtime_error("CIDR prefix length out of range: " + value);
        }
    }
    return result;
}

std::vector<Cidr> default_lan_prefixes()
{
    static const char* const defaults[] = {
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "127.0.0.0/8",
        "fc00::/7",
        "fe80::/10",
        "::1/128"
    };
    std::vector<Cidr> result;
    result.reserve(sizeof(defaults) / sizeof(defaults[0]));
    for (const char* text : defaults) {
        result.push_back(parse_cidr(text));
    }
    return result;
}

bool is_loopback_address(const krabs::ip_address& address)
{
    if (!address.is_ipv6) {
        const uint8_t* bytes = reinterpret_cast<const uint8_t*>(&address.v4);
        return bytes[0] == 127;
    }
    for (size_t i = 0; i < 15; ++i) {
        if (address.v6[i] != 0) {
            return false;
        }
    }
    return address.v6[15] == 1;
}

bool is_loopback_nic_name(const std::wstring& name)
{
    static const std::wregex pattern(
        L"^(lo|lo\\d+|loopback\\b.*)$",
        std::regex_constants::ECMAScript | std::regex_constants::icase);
    return std::regex_search(name, pattern);
}

// An IPv4 peer reached through a dual-stack socket is reported as ::ffff:a.b.c.d;
// it is IPv4 traffic on the wire and must be bucketed by the IPv4 prefixes.
krabs::ip_address normalize_peer(const krabs::ip_address& address)
{
    if (!address.is_ipv6) {
        return address;
    }
    bool mapped = address.v6[10] == 0xFF && address.v6[11] == 0xFF;
    for (size_t i = 0; mapped && i < 10; ++i) {
        mapped = address.v6[i] == 0;
    }
    if (!mapped) {
        return address;
    }
    uint32_t v4 = 0;
    std::memcpy(&v4, address.v6 + 12, sizeof(v4));
    return krabs::ip_address::from_ipv4(v4);
}

// --include-loopback promises loopback is counted as LAN whatever the prefix list holds,
// so --lan-reset must not turn it into WAN; every other peer follows the list.
bool is_lan_peer(const krabs::ip_address& peer, const std::vector<Cidr>& lan)
{
    if (is_loopback_address(peer)) {
        return true;
    }
    for (const Cidr& prefix : lan) {
        if (prefix.matches(peer)) {
            return true;
        }
    }
    return false;
}

struct Options {
    uint64_t interval_ms = 5000;
    uint64_t duration_seconds = 0;
    std::wstring output = L"etw-lan-bucket.csv";
    std::wstring session = L"auto-qb-etw-lan-bucket";
    std::vector<Cidr> lan = default_lan_prefixes();
    bool skip_loopback_events = true;
    bool include_down_nics = false;
    bool include_loopback_nics = false;
    std::optional<std::wregex> nic_include;
    std::optional<std::wregex> nic_exclude;
    bool help = false;
    bool self_test = false;
};

void print_help()
{
    std::cout
        << "etw-lan-bucket - standalone ETW LAN/WAN bucket sampler\n"
        << "Usage: etw-lan-bucket.exe [options]\n"
        << "\n"
        << "Options:\n"
        << "  --interval N        Report interval in seconds (default 5, max 3600)\n"
        << "  --duration N        Stop after N seconds; 0 means until Ctrl+C (default 0)\n"
        << "  --output PATH       CSV output path (default etw-lan-bucket.csv)\n"
        << "  --session NAME      ETW session name (default auto-qb-etw-lan-bucket)\n"
        << "  --lan CIDR[,CIDR]   Add LAN prefixes (repeatable)\n"
        << "  --lan-reset         Clear built-in LAN prefixes before applying --lan\n"
        << "  --include-loopback  Count loopback IP events as LAN (default skip)\n"
        << "  --include-down      Include down NICs in GetIfTable2 comparison\n"
        << "  --include-loopback-nic\n"
        << "                      Include loopback NICs in GetIfTable2 comparison\n"
        << "  --nic-include REGEX Include only matching NIC aliases (case-insensitive)\n"
        << "  --nic-exclude REGEX Exclude matching NIC aliases (case-insensitive)\n"
        << "  --self-test         Run pure-logic checks without ETW and exit\n"
        << "  --help              Show this help\n"
        << "\n"
        << "Run from an elevated command prompt. Build Release configuration.\n";
}

Options parse_args(int argc, wchar_t** argv)
{
    Options options;
    bool lan_reset = false;

    for (int i = 1; i < argc; ++i) {
        const std::wstring arg = argv[i];
        if (arg == L"--lan-reset") {
            lan_reset = true;
        }
    }
    if (lan_reset) {
        options.lan.clear();
    }

    for (int i = 1; i < argc; ++i) {
        const std::wstring arg = argv[i];
        const auto need_value = [&](const char* name) -> std::wstring {
            if (i + 1 >= argc) {
                throw std::runtime_error(std::string("Missing value for ") + name);
            }
            return argv[++i];
        };

        if (arg == L"--help" || arg == L"-h") {
            options.help = true;
        } else if (arg == L"--self-test") {
            options.self_test = true;
        } else if (arg == L"--interval") {
            const std::string text = wide_to_utf8(need_value("--interval"));
            options.interval_ms = parse_u64(text, "--interval", 3600) * 1000;
            if (options.interval_ms == 0) {
                throw std::runtime_error("--interval must be greater than zero");
            }
        } else if (arg == L"--duration") {
            options.duration_seconds = parse_u64(wide_to_utf8(need_value("--duration")), "--duration", 30 * 86400);
        } else if (arg == L"--output") {
            options.output = need_value("--output");
        } else if (arg == L"--session") {
            options.session = need_value("--session");
            if (options.session.empty() || options.session.size() > 200) {
                throw std::runtime_error("--session must contain 1 to 200 characters");
            }
        } else if (arg == L"--lan") {
            for (const std::string& prefix : split_csv(wide_to_utf8(need_value("--lan")))) {
                if (!prefix.empty()) {
                    options.lan.push_back(parse_cidr(prefix));
                }
            }
        } else if (arg == L"--lan-reset") {
            // Handled in the first pass so option order does not matter.
        } else if (arg == L"--include-loopback") {
            options.skip_loopback_events = false;
        } else if (arg == L"--include-down") {
            options.include_down_nics = true;
        } else if (arg == L"--include-loopback-nic") {
            options.include_loopback_nics = true;
        } else if (arg == L"--nic-include") {
            const std::wstring pattern = need_value("--nic-include");
            options.nic_include.emplace(pattern, std::regex_constants::ECMAScript | std::regex_constants::icase);
        } else if (arg == L"--nic-exclude") {
            const std::wstring pattern = need_value("--nic-exclude");
            options.nic_exclude.emplace(pattern, std::regex_constants::ECMAScript | std::regex_constants::icase);
        } else {
            throw std::runtime_error("Unknown option: " + wide_to_utf8(arg));
        }
    }
    return options;
}

std::filesystem::path resolve_safe_output(const std::wstring& output)
{
    std::error_code error;
    std::filesystem::path resolved = std::filesystem::absolute(output, error);
    if (error) {
        throw std::runtime_error("Cannot resolve output path: " + error.message());
    }

    const auto reject_symlink = [&](const std::filesystem::path& candidate) {
        const std::filesystem::file_status status = std::filesystem::symlink_status(candidate, error);
        if (error && error != std::errc::no_such_file_or_directory) {
            throw std::runtime_error("Cannot inspect output path " + candidate.string() + ": " + error.message());
        }
        error.clear();
        if (std::filesystem::is_symlink(status)) {
            throw std::runtime_error("Refusing symlink in output path: " + candidate.string());
        }
    };

    for (std::filesystem::path part = resolved.parent_path();
         !part.empty();
         part = part.parent_path()) {
        reject_symlink(part);
        if (part == part.root_path()) {
            break;
        }
    }
    reject_symlink(resolved);
    return resolved;
}

struct Counters {
    std::atomic<uint64_t> callback_events{0};
    std::atomic<uint64_t> parse_fail_events{0};
    std::atomic<uint64_t> parse_fail_bytes{0};
    std::atomic<uint64_t> loopback_skipped_events{0};
    std::atomic<uint64_t> loopback_skipped_bytes{0};
    std::atomic<uint64_t> provider_error_events{0};
    std::atomic<uint64_t> tcp_lan_tx{0};
    std::atomic<uint64_t> tcp_lan_rx{0};
    std::atomic<uint64_t> tcp_wan_tx{0};
    std::atomic<uint64_t> tcp_wan_rx{0};
    std::atomic<uint64_t> udp_lan_tx{0};
    std::atomic<uint64_t> udp_lan_rx{0};
    std::atomic<uint64_t> udp_wan_tx{0};
    std::atomic<uint64_t> udp_wan_rx{0};

    struct Snapshot {
        uint64_t callback_events;
        uint64_t parse_fail_events;
        uint64_t parse_fail_bytes;
        uint64_t loopback_skipped_events;
        uint64_t loopback_skipped_bytes;
        uint64_t provider_error_events;
        uint64_t tcp_lan_tx;
        uint64_t tcp_lan_rx;
        uint64_t tcp_wan_tx;
        uint64_t tcp_wan_rx;
        uint64_t udp_lan_tx;
        uint64_t udp_lan_rx;
        uint64_t udp_wan_tx;
        uint64_t udp_wan_rx;
    };

    Snapshot snapshot_and_reset()
    {
        return {
            callback_events.exchange(0, std::memory_order_relaxed),
            parse_fail_events.exchange(0, std::memory_order_relaxed),
            parse_fail_bytes.exchange(0, std::memory_order_relaxed),
            loopback_skipped_events.exchange(0, std::memory_order_relaxed),
            loopback_skipped_bytes.exchange(0, std::memory_order_relaxed),
            provider_error_events.exchange(0, std::memory_order_relaxed),
            tcp_lan_tx.exchange(0, std::memory_order_relaxed),
            tcp_lan_rx.exchange(0, std::memory_order_relaxed),
            tcp_wan_tx.exchange(0, std::memory_order_relaxed),
            tcp_wan_rx.exchange(0, std::memory_order_relaxed),
            udp_lan_tx.exchange(0, std::memory_order_relaxed),
            udp_lan_rx.exchange(0, std::memory_order_relaxed),
            udp_wan_tx.exchange(0, std::memory_order_relaxed),
            udp_wan_rx.exchange(0, std::memory_order_relaxed)
        };
    }

    void add(bool tcp, bool transmit, bool lan, uint64_t bytes)
    {
        std::atomic<uint64_t>* target = nullptr;
        if (tcp) {
            if (lan) {
                target = transmit ? &tcp_lan_tx : &tcp_lan_rx;
            } else {
                target = transmit ? &tcp_wan_tx : &tcp_wan_rx;
            }
        } else {
            if (lan) {
                target = transmit ? &udp_lan_tx : &udp_lan_rx;
            } else {
                target = transmit ? &udp_wan_tx : &udp_wan_rx;
            }
        }
        target->fetch_add(bytes, std::memory_order_relaxed);
    }
};

bool map_event_id(unsigned short id, bool& tcp, bool& transmit)
{
    switch (id) {
    case 10: // TCP IPv4 send
    case 26: // TCP IPv6 send
        tcp = true;
        transmit = true;
        return true;
    case 11: // TCP IPv4 receive
    case 27: // TCP IPv6 receive
        tcp = true;
        transmit = false;
        return true;
    case 42: // UDP IPv4 send
    case 58: // UDP IPv6 send
        tcp = false;
        transmit = true;
        return true;
    case 43: // UDP IPv4 receive
    case 59: // UDP IPv6 receive
        tcp = false;
        transmit = false;
        return true;
    default:
        return false;
    }
}

uint64_t read_event_size(krabs::parser& parser)
{
    uint32_t size32 = 0;
    if (parser.try_parse<uint32_t>(L"size", size32)) {
        return size32;
    }
    uint64_t size64 = 0;
    if (parser.try_parse<uint64_t>(L"size", size64)) {
        return size64;
    }
    throw std::runtime_error("Event property size was not found");
}

// Which event property holds the remote address. TCP events name the endpoints from the
// local socket's side in both directions: saddr is this machine and daddr the peer, so a
// receive event carries the peer in daddr as well. UDP receive events keep packet order and
// carry the sender in saddr. Measured on build 26300: IPv4 and IPv6 on actively opened
// connections, IPv6 on an accepted one, and an IPv4 accepted connection was checked against
// a PerfView event trace. Reading saddr on TCP receive put a direct public download in the
// LAN bucket, because saddr was the local address. The provider's own event messages word
// TCP receive like UDP receive, so they cannot be followed literally.
const wchar_t* peer_field_name(bool tcp, bool transmit) noexcept
{
    return transmit || tcp ? L"daddr" : L"saddr";
}

void on_network_event(
    const EVENT_RECORD& record,
    const krabs::trace_context& context,
    const Options& options,
    Counters& counters)
{
    counters.callback_events.fetch_add(1, std::memory_order_relaxed);

    bool tcp = false;
    bool transmit = false;
    if (!map_event_id(record.EventHeader.EventDescriptor.Id, tcp, transmit)) {
        return;
    }

    uint64_t bytes = 0;
    try {
        krabs::schema schema(record, context.schema_locator);
        krabs::parser parser(schema);
        bytes = read_event_size(parser);

        const wchar_t* peer_field = peer_field_name(tcp, transmit);
        const krabs::ip_address peer = normalize_peer(parser.parse<krabs::ip_address>(peer_field));

        if (options.skip_loopback_events && is_loopback_address(peer)) {
            counters.loopback_skipped_events.fetch_add(1, std::memory_order_relaxed);
            counters.loopback_skipped_bytes.fetch_add(bytes, std::memory_order_relaxed);
            return;
        }

        counters.add(tcp, transmit, is_lan_peer(peer, options.lan), bytes);
    } catch (...) {
        counters.parse_fail_events.fetch_add(1, std::memory_order_relaxed);
        counters.parse_fail_bytes.fetch_add(bytes, std::memory_order_relaxed);
    }
}

struct NicTotals {
    uint64_t rx = 0;
    uint64_t tx = 0;
    uint64_t rows = 0;
    ULONG status = ERROR_SUCCESS;
    // Which call produced a non-success status; empty while status is NO_ERROR.
    const char* failed_call = "";
};

std::string nic_read_failure(const NicTotals& nic)
{
    return std::string("NIC table read failed at ") + nic.failed_call +
           ", status=" + std::to_string(nic.status);
}

// GTM's NIC universe is psutil.net_if_stats(), i.e. the adapters GetAdaptersAddresses
// lists (psutil/arch/windows/net.c, psutil_net_if_stats). GetIfTable2 alone also lists
// NDIS filter instances ("<alias>-QoS Packet Scheduler-0000", WFP lightweight filters)
// whose octets mirror the base adapter, so summing the raw table counts the same wire
// bytes once per filter. Octets still come from GetIfTable2, same call as GTM's native path.
ULONG read_adapter_aliases(std::set<std::wstring>& aliases)
{
    std::vector<uint8_t> buffer(16 * 1024);
    ULONG status = ERROR_SUCCESS;
    for (int attempt = 0; attempt < 3; ++attempt) {
        ULONG size = static_cast<ULONG>(buffer.size());
        status = ::GetAdaptersAddresses(
            AF_UNSPEC, 0, nullptr,
            reinterpret_cast<PIP_ADAPTER_ADDRESSES>(buffer.data()), &size);
        if (status != ERROR_BUFFER_OVERFLOW) {
            break;
        }
        buffer.resize(size);
    }
    if (status != NO_ERROR) {
        return status;
    }
    aliases.clear();
    for (auto* adapter = reinterpret_cast<PIP_ADAPTER_ADDRESSES>(buffer.data());
         adapter != nullptr;
         adapter = adapter->Next) {
        if (adapter->FriendlyName != nullptr && adapter->FriendlyName[0] != L'\0') {
            aliases.insert(adapter->FriendlyName);
        }
    }
    return status;
}

// Pure row rule shared by read_nic_totals and the self-test. An alias is counted at
// most once: GTM treats an alias that hits several table rows as an unmappable name.
bool selects_nic_alias(
    const std::wstring& alias,
    bool up,
    const Options& options,
    const std::set<std::wstring>& universe,
    std::set<std::wstring>& counted)
{
    if (universe.find(alias) == universe.end()) {
        return false;
    }
    if (!options.include_down_nics && !up) {
        return false;
    }
    if (!options.include_loopback_nics && is_loopback_nic_name(alias)) {
        return false;
    }
    if (options.nic_include && !std::regex_search(alias, *options.nic_include)) {
        return false;
    }
    if (options.nic_exclude && std::regex_search(alias, *options.nic_exclude)) {
        return false;
    }
    return counted.insert(alias).second;
}

NicTotals read_nic_totals(const Options& options, std::vector<std::wstring>* names = nullptr)
{
    NicTotals result;
    std::set<std::wstring> universe;
    result.status = read_adapter_aliases(universe);
    if (result.status != NO_ERROR) {
        result.failed_call = "GetAdaptersAddresses";
        return result;
    }

    PMIB_IF_TABLE2 table = nullptr;
    result.status = ::GetIfTable2(&table);
    if (result.status != NO_ERROR || table == nullptr) {
        result.status = result.status == NO_ERROR ? ERROR_OUTOFMEMORY : result.status;
        result.failed_call = "GetIfTable2";
        return result;
    }

    struct TableGuard {
        PMIB_IF_TABLE2 value;
        ~TableGuard() { if (value != nullptr) ::FreeMibTable(value); }
    } guard{table};

    std::set<std::wstring> counted;
    for (ULONG i = 0; i < table->NumEntries; ++i) {
        const MIB_IF_ROW2& row = table->Table[i];
        const std::wstring alias(row.Alias);
        const bool up = row.OperStatus == IfOperStatusUp && row.AdminStatus == 1;
        if (!selects_nic_alias(alias, up, options, universe, counted)) {
            continue;
        }
        result.rx += row.InOctets;
        result.tx += row.OutOctets;
        ++result.rows;
        if (names != nullptr) {
            names->push_back(alias);
        }
    }
    return result;
}

struct SessionStats {
    ULONG status = ERROR_SUCCESS;
    uint32_t events_lost = 0;
    uint32_t buffers_lost = 0;
};

SessionStats query_session_stats(const std::wstring& session)
{
    struct PropertiesBuffer {
        EVENT_TRACE_PROPERTIES properties;
        WCHAR logger_name[512];
    } buffer{};
    buffer.properties.Wnode.BufferSize = sizeof(buffer);
    buffer.properties.Wnode.Flags = WNODE_FLAG_TRACED_GUID;
    buffer.properties.LoggerNameOffset = offsetof(PropertiesBuffer, logger_name);

    SessionStats result;
    result.status = ::ControlTraceW(
        NULL, session.c_str(), &buffer.properties, EVENT_TRACE_CONTROL_QUERY);
    if (result.status == ERROR_SUCCESS) {
        result.events_lost = buffer.properties.EventsLost;
        result.buffers_lost = buffer.properties.RealTimeBuffersLost;
    }
    return result;
}

uint64_t delta_or_zero(uint64_t current, uint64_t previous, bool& reset)
{
    if (current < previous) {
        reset = true;
        return 0;
    }
    return current - previous;
}

struct ProcessLoad {
    uint64_t cpu_ms = 0;
    uint64_t working_set = 0;
};

// Own-process cost, so an unattended long run can answer "is resident sampling acceptable".
ProcessLoad read_process_load()
{
    ProcessLoad result;
    FILETIME creation{};
    FILETIME exit_time{};
    FILETIME kernel{};
    FILETIME user{};
    if (::GetProcessTimes(::GetCurrentProcess(), &creation, &exit_time, &kernel, &user)) {
        const auto to_ms = [](const FILETIME& value) {
            return ((static_cast<uint64_t>(value.dwHighDateTime) << 32) | value.dwLowDateTime) / 10000;
        };
        result.cpu_ms = to_ms(kernel) + to_ms(user);
    }
    PROCESS_MEMORY_COUNTERS memory{};
    if (::K32GetProcessMemoryInfo(::GetCurrentProcess(), &memory, sizeof(memory))) {
        result.working_set = memory.WorkingSetSize;
    }
    return result;
}

std::string local_timestamp()
{
    const auto now = std::chrono::system_clock::now();
    const std::time_t raw = std::chrono::system_clock::to_time_t(now);
    std::tm local{};
    ::localtime_s(&local, &raw);
    std::ostringstream out;
    out << std::put_time(&local, "%Y-%m-%dT%H:%M:%S");
    return out.str();
}

std::string csv_header()
{
    return "timestamp_local,elapsed_seconds,interval_seconds,nic_rows,"
           "nic_rx_delta,nic_tx_delta,nic_total_delta,"
           "nic_rx_cumulative,nic_tx_cumulative,nic_total_cumulative,nic_resets,"
           "etw_callback_events,etw_parse_fail_events,etw_parse_fail_bytes,"
           "etw_loopback_skipped_events,etw_loopback_skipped_bytes,"
           "etw_provider_error_events,"
           "tcp_lan_tx_bytes,tcp_lan_rx_bytes,tcp_wan_tx_bytes,tcp_wan_rx_bytes,"
           "udp_lan_tx_bytes,udp_lan_rx_bytes,udp_wan_tx_bytes,udp_wan_rx_bytes,"
           "etw_lan_bytes,etw_wan_bytes,etw_total_bytes,"
           "etw_lan_cumulative,etw_wan_cumulative,etw_total_cumulative,"
           "etw_lost_delta,etw_buffers_lost_delta,"
           "etw_events_lost_total,etw_buffers_lost_total,etw_query_status,"
           "proc_cpu_ms_delta,proc_cpu_ms_cumulative,proc_working_set_bytes\n";
}

void write_header(std::ostream& csv)
{
    csv << csv_header();
}

struct CsvRow {
    std::string timestamp;
    double elapsed = 0;
    double interval = 0;
    uint64_t nic_rows = 0;
    uint64_t nic_rx_delta = 0;
    uint64_t nic_tx_delta = 0;
    uint64_t nic_total_delta = 0;
    uint64_t nic_rx_cumulative = 0;
    uint64_t nic_tx_cumulative = 0;
    uint64_t nic_total_cumulative = 0;
    uint64_t nic_resets = 0;
    uint64_t callback_events = 0;
    uint64_t parse_fail_events = 0;
    uint64_t parse_fail_bytes = 0;
    uint64_t loopback_skipped_events = 0;
    uint64_t loopback_skipped_bytes = 0;
    uint64_t provider_error_events = 0;
    uint64_t tcp_lan_tx = 0;
    uint64_t tcp_lan_rx = 0;
    uint64_t tcp_wan_tx = 0;
    uint64_t tcp_wan_rx = 0;
    uint64_t udp_lan_tx = 0;
    uint64_t udp_lan_rx = 0;
    uint64_t udp_wan_tx = 0;
    uint64_t udp_wan_rx = 0;
    uint64_t etw_lan = 0;
    uint64_t etw_wan = 0;
    uint64_t etw_total = 0;
    uint64_t etw_lan_cumulative = 0;
    uint64_t etw_wan_cumulative = 0;
    uint64_t etw_total_cumulative = 0;
    uint64_t etw_lost_delta = 0;
    uint64_t etw_buffers_lost_delta = 0;
    uint32_t etw_events_lost_total = 0;
    uint32_t etw_buffers_lost_total = 0;
    ULONG etw_query_status = ERROR_SUCCESS;
    uint64_t proc_cpu_ms_delta = 0;
    uint64_t proc_cpu_ms_cumulative = 0;
    uint64_t proc_working_set_bytes = 0;
};

void write_row(std::ostream& csv, const CsvRow& row)
{
    csv << std::fixed << std::setprecision(3)
        << row.timestamp << ','
        << row.elapsed << ','
        << row.interval << ','
        << row.nic_rows << ','
        << row.nic_rx_delta << ','
        << row.nic_tx_delta << ','
        << row.nic_total_delta << ','
        << row.nic_rx_cumulative << ','
        << row.nic_tx_cumulative << ','
        << row.nic_total_cumulative << ','
        << row.nic_resets << ','
        << row.callback_events << ','
        << row.parse_fail_events << ','
        << row.parse_fail_bytes << ','
        << row.loopback_skipped_events << ','
        << row.loopback_skipped_bytes << ','
        << row.provider_error_events << ','
        << row.tcp_lan_tx << ','
        << row.tcp_lan_rx << ','
        << row.tcp_wan_tx << ','
        << row.tcp_wan_rx << ','
        << row.udp_lan_tx << ','
        << row.udp_lan_rx << ','
        << row.udp_wan_tx << ','
        << row.udp_wan_rx << ','
        << row.etw_lan << ','
        << row.etw_wan << ','
        << row.etw_total << ','
        << row.etw_lan_cumulative << ','
        << row.etw_wan_cumulative << ','
        << row.etw_total_cumulative << ','
        << row.etw_lost_delta << ','
        << row.etw_buffers_lost_delta << ','
        << row.etw_events_lost_total << ','
        << row.etw_buffers_lost_total << ','
        << row.etw_query_status << ','
        << row.proc_cpu_ms_delta << ','
        << row.proc_cpu_ms_cumulative << ','
        << row.proc_working_set_bytes << '\n';
    csv.flush();
}

using steady_clock = std::chrono::steady_clock;

double seconds_between(steady_clock::time_point from, steady_clock::time_point to)
{
    return std::chrono::duration<double>(to - from).count();
}

void wait_until(steady_clock::time_point deadline)
{
    while (!g_stop.load(std::memory_order_relaxed) && steady_clock::now() < deadline) {
        const auto remaining = std::chrono::duration_cast<std::chrono::milliseconds>(
            deadline - steady_clock::now());
        std::this_thread::sleep_for(std::min(std::chrono::milliseconds(50), remaining));
    }
}

void run_self_test()
{
    const auto ipv4 = [](const char* text) {
        IN_ADDR addr{};
        if (::InetPtonA(AF_INET, text, &addr) != 1) {
            throw std::runtime_error(std::string("self-test bad IPv4 literal: ") + text);
        }
        DWORD raw = 0;
        std::memcpy(&raw, &addr, sizeof(raw));
        return krabs::ip_address::from_ipv4(raw);
    };
    const auto ipv6 = [](const char* text) {
        BYTE bytes[16]{};
        if (::InetPtonA(AF_INET6, text, bytes) != 1) {
            throw std::runtime_error(std::string("self-test bad IPv6 literal: ") + text);
        }
        return krabs::ip_address::from_ipv6(bytes);
    };

    const Cidr lan = parse_cidr("192.168.1.0/24");
    if (!lan.matches(ipv4("192.168.1.42")) || lan.matches(ipv4("192.168.2.42"))) {
        throw std::runtime_error("self-test failed: IPv4 CIDR match");
    }
    const Cidr link_local = parse_cidr("fe80::/10");
    if (!link_local.matches(ipv6("fe80::1")) || link_local.matches(ipv6("2001:db8::1"))) {
        throw std::runtime_error("self-test failed: IPv6 CIDR match");
    }
    bool invalid_rejected = false;
    try {
        parse_cidr("999.1.1.1/24");
    } catch (...) {
        invalid_rejected = true;
    }
    if (!invalid_rejected) {
        throw std::runtime_error("self-test failed: invalid CIDR accepted");
    }

    bool tcp = false;
    bool transmit = false;
    if (!map_event_id(10, tcp, transmit) || !tcp || !transmit) {
        throw std::runtime_error("self-test failed: event 10 mapping");
    }
    if (!map_event_id(43, tcp, transmit) || tcp || transmit) {
        throw std::runtime_error("self-test failed: event 43 mapping");
    }
    if (map_event_id(14, tcp, transmit)) {
        throw std::runtime_error("self-test failed: retransmit event must be excluded");
    }
    // TCP receive carries the peer in daddr like a send; only UDP receive uses saddr.
    if (std::wcscmp(peer_field_name(true, true), L"daddr") != 0 ||
        std::wcscmp(peer_field_name(true, false), L"daddr") != 0 ||
        std::wcscmp(peer_field_name(false, true), L"daddr") != 0 ||
        std::wcscmp(peer_field_name(false, false), L"saddr") != 0) {
        throw std::runtime_error("self-test failed: peer field per protocol and direction");
    }

    if (!is_loopback_address(ipv4("127.0.0.1")) || !is_loopback_address(ipv6("::1")) ||
        is_loopback_address(ipv4("8.8.8.8"))) {
        throw std::runtime_error("self-test failed: loopback detection");
    }

    const krabs::ip_address mapped = normalize_peer(ipv6("::ffff:192.168.1.42"));
    if (mapped.is_ipv6 || !lan.matches(mapped) || link_local.matches(mapped) ||
        !is_loopback_address(normalize_peer(ipv6("::ffff:127.0.0.1"))) ||
        !normalize_peer(ipv6("2001:db8::1")).is_ipv6) {
        throw std::runtime_error("self-test failed: IPv4-mapped peer normalization");
    }

    {
        // An empty list is --lan-reset: loopback stays LAN, every other peer is WAN.
        const std::vector<Cidr> empty;
        if (!is_lan_peer(ipv4("127.0.0.1"), empty) || !is_lan_peer(ipv6("::1"), empty) ||
            !is_lan_peer(normalize_peer(ipv6("::ffff:127.0.0.1")), empty) ||
            is_lan_peer(ipv4("192.168.1.42"), empty) || is_lan_peer(ipv4("8.8.8.8"), empty)) {
            throw std::runtime_error("self-test failed: LAN/WAN decision with an empty prefix list");
        }
        const std::vector<Cidr> one{lan};
        if (!is_lan_peer(ipv4("192.168.1.42"), one) || is_lan_peer(ipv4("192.168.2.42"), one) ||
            !is_lan_peer(ipv6("::1"), one)) {
            throw std::runtime_error("self-test failed: LAN/WAN decision with a prefix list");
        }
    }

    {
        // U+4EE5 U+592A U+7F51 is the alias of the base adapter; NDIS filter rows
        // append a suffix to it and mirror its octets.
        const std::wstring base = L"\u4ee5\u592a\u7f51";
        Options options;
        std::set<std::wstring> counted;
        const std::set<std::wstring> universe{base, L"Loopback Pseudo-Interface 1", L"down0"};
        const auto selected = [&](const std::wstring& alias, bool up) {
            return selects_nic_alias(alias, up, options, universe, counted);
        };
        if (!selected(base, true)) {
            throw std::runtime_error("self-test failed: NIC universe selection");
        }
        if (selected(base + L"-QoS Packet Scheduler-0000", true) ||
            selected(base, true) ||
            selected(L"Loopback Pseudo-Interface 1", true) ||
            selected(L"down0", false) ||
            selected(L"unlisted", true)) {
            throw std::runtime_error("self-test failed: NIC universe selection");
        }
        options.include_down_nics = true;
        options.include_loopback_nics = true;
        if (!selected(L"down0", false) || !selected(L"Loopback Pseudo-Interface 1", true)) {
            throw std::runtime_error("self-test failed: NIC include switches");
        }
    }

    bool reset = false;
    if (delta_or_zero(100, 40, reset) != 60 || reset) {
        throw std::runtime_error("self-test failed: normal delta");
    }
    if (delta_or_zero(30, 40, reset) != 0 || !reset) {
        throw std::runtime_error("self-test failed: counter reset");
    }

    const auto count_columns = [](const std::string& text) {
        return static_cast<size_t>(std::count(text.begin(), text.end(), ',')) + 1;
    };
    std::ostringstream header;
    std::ostringstream row;
    write_header(header);
    write_row(row, CsvRow{});
    if (count_columns(header.str()) != count_columns(row.str())) {
        throw std::runtime_error("self-test failed: CSV header/row column count mismatch");
    }

    std::cout << "self-test OK\n";
}

void run_reporter(
    const Options& options,
    Counters& counters,
    const NicTotals& nic_start,
    const SessionStats& initial_stats,
    std::ofstream& csv)
{
    const auto start = steady_clock::now();
    auto last_report = start;
    NicTotals nic_previous = nic_start;
    uint64_t etw_lan_cumulative = 0;
    uint64_t etw_wan_cumulative = 0;
    uint64_t nic_resets = 0;
    uint32_t lost_previous = initial_stats.events_lost;
    uint32_t buffers_lost_previous = initial_stats.buffers_lost;
    bool have_lost_baseline = initial_stats.status == ERROR_SUCCESS;
    ULONG last_nic_status = ERROR_SUCCESS;
    ULONG last_query_status = ERROR_SUCCESS;
    uint64_t tick = 1;
    uint64_t proc_cpu_previous = 0;

    const auto emit = [&](steady_clock::time_point now) {
        const Counters::Snapshot snapshot = counters.snapshot_and_reset();
        const ProcessLoad load = read_process_load();
        bool cpu_reset = false;
        const uint64_t proc_cpu_ms_delta = delta_or_zero(load.cpu_ms, proc_cpu_previous, cpu_reset);
        proc_cpu_previous = load.cpu_ms;
        const NicTotals nic = read_nic_totals(options);
        if (nic.status != last_nic_status) {
            if (nic.status != NO_ERROR) {
                warn(nic_read_failure(nic));
            }
            last_nic_status = nic.status;
        }

        bool reset = false;
        const uint64_t nic_rx_delta = nic.status == NO_ERROR ? delta_or_zero(nic.rx, nic_previous.rx, reset) : 0;
        bool reset_tx = false;
        const uint64_t nic_tx_delta = nic.status == NO_ERROR ? delta_or_zero(nic.tx, nic_previous.tx, reset_tx) : 0;
        reset = reset || reset_tx;
        if (reset) {
            ++nic_resets;
        }
        if (nic.status == NO_ERROR) {
            nic_previous = nic;
        }

        bool start_reset = false;
        const uint64_t nic_rx_cumulative = nic.status == NO_ERROR ? delta_or_zero(nic.rx, nic_start.rx, start_reset) : 0;
        bool start_reset_tx = false;
        const uint64_t nic_tx_cumulative = nic.status == NO_ERROR ? delta_or_zero(nic.tx, nic_start.tx, start_reset_tx) : 0;

        const uint64_t etw_lan =
            snapshot.tcp_lan_tx + snapshot.tcp_lan_rx +
            snapshot.udp_lan_tx + snapshot.udp_lan_rx;
        const uint64_t etw_wan =
            snapshot.tcp_wan_tx + snapshot.tcp_wan_rx +
            snapshot.udp_wan_tx + snapshot.udp_wan_rx;
        etw_lan_cumulative += etw_lan;
        etw_wan_cumulative += etw_wan;

        const SessionStats stats = query_session_stats(options.session);
        if (stats.status != last_query_status) {
            if (stats.status != ERROR_SUCCESS) {
                warn("ETW query failed, status=" + std::to_string(stats.status));
            }
            last_query_status = stats.status;
        }
        uint64_t lost_delta = 0;
        uint64_t buffers_lost_delta = 0;
        if (stats.status == ERROR_SUCCESS) {
            if (!have_lost_baseline) {
                lost_previous = stats.events_lost;
                buffers_lost_previous = stats.buffers_lost;
                have_lost_baseline = true;
            } else {
                bool ignored_reset = false;
                lost_delta = delta_or_zero(stats.events_lost, lost_previous, ignored_reset);
                buffers_lost_delta = delta_or_zero(stats.buffers_lost, buffers_lost_previous, ignored_reset);
            }
            lost_previous = stats.events_lost;
            buffers_lost_previous = stats.buffers_lost;
        }

        CsvRow row;
        row.timestamp = local_timestamp();
        row.elapsed = seconds_between(start, now);
        row.interval = seconds_between(last_report, now);
        row.nic_rows = nic.rows;
        row.nic_rx_delta = nic_rx_delta;
        row.nic_tx_delta = nic_tx_delta;
        row.nic_total_delta = nic_rx_delta + nic_tx_delta;
        row.nic_rx_cumulative = nic_rx_cumulative;
        row.nic_tx_cumulative = nic_tx_cumulative;
        row.nic_total_cumulative = nic_rx_cumulative + nic_tx_cumulative;
        row.nic_resets = nic_resets;
        row.callback_events = snapshot.callback_events;
        row.parse_fail_events = snapshot.parse_fail_events;
        row.parse_fail_bytes = snapshot.parse_fail_bytes;
        row.loopback_skipped_events = snapshot.loopback_skipped_events;
        row.loopback_skipped_bytes = snapshot.loopback_skipped_bytes;
        row.provider_error_events = snapshot.provider_error_events;
        row.tcp_lan_tx = snapshot.tcp_lan_tx;
        row.tcp_lan_rx = snapshot.tcp_lan_rx;
        row.tcp_wan_tx = snapshot.tcp_wan_tx;
        row.tcp_wan_rx = snapshot.tcp_wan_rx;
        row.udp_lan_tx = snapshot.udp_lan_tx;
        row.udp_lan_rx = snapshot.udp_lan_rx;
        row.udp_wan_tx = snapshot.udp_wan_tx;
        row.udp_wan_rx = snapshot.udp_wan_rx;
        row.etw_lan = etw_lan;
        row.etw_wan = etw_wan;
        row.etw_total = etw_lan + etw_wan;
        row.etw_lan_cumulative = etw_lan_cumulative;
        row.etw_wan_cumulative = etw_wan_cumulative;
        row.etw_total_cumulative = etw_lan_cumulative + etw_wan_cumulative;
        row.etw_lost_delta = lost_delta;
        row.etw_buffers_lost_delta = buffers_lost_delta;
        row.etw_events_lost_total = stats.events_lost;
        row.etw_buffers_lost_total = stats.buffers_lost;
        row.etw_query_status = stats.status;
        row.proc_cpu_ms_delta = proc_cpu_ms_delta;
        row.proc_cpu_ms_cumulative = load.cpu_ms;
        row.proc_working_set_bytes = load.working_set;
        write_row(csv, row);
        last_report = now;
    };

    while (!g_stop.load(std::memory_order_relaxed)) {
        const auto now = steady_clock::now();
        const double elapsed = seconds_between(start, now);
        if (options.duration_seconds != 0 && elapsed >= static_cast<double>(options.duration_seconds)) {
            break;
        }
        auto deadline = start + std::chrono::milliseconds(
            static_cast<int64_t>(tick * options.interval_ms));
        if (options.duration_seconds != 0) {
            const auto limit = start + std::chrono::seconds(static_cast<int64_t>(options.duration_seconds));
            if (deadline > limit) {
                deadline = limit;
            }
        }
        wait_until(deadline);
        if (g_stop.load(std::memory_order_relaxed)) {
            break;
        }
        emit(steady_clock::now());
        ++tick;
    }

    const auto final_now = steady_clock::now();
    if (seconds_between(last_report, final_now) >= 0.05) {
        emit(final_now);
    }
}

void configure_trace(krabs::user_trace& trace)
{
    SYSTEM_INFO system_info{};
    ::GetSystemInfo(&system_info);
    const ULONG cores = system_info.dwNumberOfProcessors == 0 ? 1 : system_info.dwNumberOfProcessors;

    EVENT_TRACE_PROPERTIES properties{};
    properties.BufferSize = 256;
    properties.MinimumBuffers = std::max<ULONG>(16, cores * 2);
    properties.MaximumBuffers = std::max<ULONG>(128, cores * 16);
    properties.FlushTimer = 1;
    // Leave LogFileMode zero so krabs uses real-time + no-per-processor buffering.
    trace.set_trace_properties(&properties);
}

} // namespace

int wmain(int argc, wchar_t** argv)
{
    try {
        Options options = parse_args(argc, argv);
        if (options.help) {
            print_help();
            return 0;
        }
        if (options.self_test) {
            run_self_test();
            return 0;
        }

        if (!::SetConsoleCtrlHandler(console_ctrl_handler, TRUE)) {
            warn("SetConsoleCtrlHandler failed; Ctrl+C flush may be unavailable");
        }

        const std::filesystem::path output_path = resolve_safe_output(options.output);
        options.output = output_path.wstring();
        const std::filesystem::path parent = output_path.parent_path();
        if (!parent.empty()) {
            std::filesystem::create_directories(parent);
        }
        // Decide on the existing file before opening for append: tellp() on an append stream
        // reports 0 for a non-empty file, which used to write the header twice on a restart.
        // Only a missing or empty file may get a header; a non-empty file must be readable and
        // start with this build's header, because a file left by another build may carry a
        // different column set and appending to it would shift every value under the wrong name.
        std::error_code size_error;
        const uintmax_t existing_size = std::filesystem::file_size(output_path, size_error);
        const bool exists = !size_error || std::filesystem::exists(output_path);
        const bool non_empty = exists && (size_error || existing_size > 0);
        if (non_empty) {
            std::ifstream existing(output_path);
            std::string first_line;
            if (!existing || !std::getline(existing, first_line)) {
                throw std::runtime_error(
                    "Cannot read the header of the existing CSV; use another --output or remove the old file: " +
                    wide_to_utf8(options.output));
            }
            if (trim(first_line) + "\n" != csv_header()) {
                throw std::runtime_error(
                    "Existing CSV header does not match this build; use another --output or remove the old file: " +
                    wide_to_utf8(options.output));
            }
        }

        std::ofstream csv(output_path, std::ios::app);
        if (!csv) {
            throw std::runtime_error("Cannot open CSV output: " + wide_to_utf8(options.output));
        }
        if (!non_empty) {
            write_header(csv);
        }

        std::vector<std::wstring> selected_nic_aliases;
        const NicTotals nic_start = read_nic_totals(options, &selected_nic_aliases);
        if (nic_start.status != NO_ERROR) {
            warn(nic_read_failure(nic_start));
        }

        std::cout << "Session: " << wide_to_utf8(options.session) << "\n"
                  << "Output: " << wide_to_utf8(options.output) << "\n"
                  << "Interval: " << options.interval_ms / 1000 << "s\n"
                  << "Duration: " << options.duration_seconds << "s (0=until Ctrl+C)\n"
                  << "LAN prefixes: " << options.lan.size() << "\n"
                  << "Loopback IP events: " << (options.skip_loopback_events ? "skipped" : "counted as LAN") << "\n"
                  << "Selected NICs at start: " << nic_start.rows << "\n";
        for (const std::wstring& alias : selected_nic_aliases) {
            std::cout << "  NIC: " << wide_to_utf8(alias) << "\n";
        }
        std::cout << std::flush;

        const krabs::guid network_guid(L"{7dd42a49-5329-4832-8dfd-43d979153a88}");
        krabs::provider<> provider(network_guid);
        provider.any(std::numeric_limits<ULONGLONG>::max());
        provider.level(5);

        Counters counters;
        krabs::event_filter network_filter(std::vector<unsigned short>{
            10, 11, 26, 27, 42, 43, 58, 59
        });
        network_filter.add_on_event_callback(
            [&](const EVENT_RECORD& record, const krabs::trace_context& context) {
                on_network_event(record, context, options, counters);
            });
        provider.add_filter(network_filter);
        provider.add_on_error_callback(
            [&](const EVENT_RECORD&, const std::string&) {
                counters.provider_error_events.fetch_add(1, std::memory_order_relaxed);
            });

        const SessionStats preflight = query_session_stats(options.session);
        if (preflight.status == ERROR_SUCCESS) {
            throw std::runtime_error(
                "ETW session already exists: " + wide_to_utf8(options.session) +
                "; stop it explicitly before retrying");
        }
        if (preflight.status != ERROR_WMI_INSTANCE_NOT_FOUND) {
            throw std::runtime_error(
                "ETW session preflight failed, status=" + std::to_string(preflight.status));
        }

        krabs::user_trace trace(options.session);
        configure_trace(trace);
        trace.enable(provider);
        trace.open();
        const SessionStats baseline_stats = query_session_stats(options.session);
        if (baseline_stats.status != ERROR_SUCCESS) {
            warn("Initial ETW stats query failed, status=" + std::to_string(baseline_stats.status));
        }

        std::cout << "Press Ctrl+C to stop and flush.\n" << std::flush;

        std::exception_ptr consumer_error = nullptr;
        std::exception_ptr reporter_error = nullptr;

        std::thread consumer([&]() {
            try {
                trace.process();
            } catch (...) {
                consumer_error = std::current_exception();
                g_stop.store(true, std::memory_order_relaxed);
            }
        });

        std::thread reporter([&]() {
            try {
                run_reporter(options, counters, nic_start, baseline_stats, csv);
            } catch (...) {
                reporter_error = std::current_exception();
                g_stop.store(true, std::memory_order_relaxed);
            }
        });

        reporter.join();
        g_stop.store(true, std::memory_order_relaxed);
        try {
            trace.stop();
        } catch (const std::exception& error) {
            warn(std::string("trace.stop failed: ") + error.what());
        }
        consumer.join();

        if (consumer_error) {
            std::rethrow_exception(consumer_error);
        }
        if (reporter_error) {
            std::rethrow_exception(reporter_error);
        }
        std::cout << "Done. CSV: " << wide_to_utf8(options.output) << "\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "ERROR: " << error.what() << "\n";
        return 1;
    }
}
