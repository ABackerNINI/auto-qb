#include "gtm/etw_session.hpp"

#include <algorithm>
#include <array>
#include <cstring>
#include <limits>
#include <vector>

#include <evntrace.h>

#include "gtm/etw_session.hpp"

#include "krabs/krabs.hpp"

#include "gtm/pipe_protocol.hpp"

namespace gtm::collector {
namespace {

constexpr wchar_t kNetworkProviderGuid[] = L"{7dd42a49-5329-4832-8dfd-43d979153a88}";

// ControlTraceW 查询会话状态; ERROR_SUCCESS 表示会话存在, ERROR_WMI_INSTANCE_NOT_FOUND 表示不存在。
SessionStatus query_session_stats(const std::wstring& session_name) {
    struct PropertiesBuffer {
        EVENT_TRACE_PROPERTIES properties;
        WCHAR logger_name[512];
    } buffer{};
    buffer.properties.Wnode.BufferSize = sizeof(buffer);
    buffer.properties.Wnode.Flags = WNODE_FLAG_TRACED_GUID;
    buffer.properties.LoggerNameOffset = offsetof(PropertiesBuffer, logger_name);

    SessionStatus result;
    result.query_status = static_cast<int>(::ControlTraceW(
        NULL, session_name.c_str(), &buffer.properties, EVENT_TRACE_CONTROL_QUERY));
    if (result.query_status == ERROR_SUCCESS) {
        result.exists = true;
        result.events_lost = buffer.properties.EventsLost;
        result.buffers_lost = buffer.properties.RealTimeBuffersLost;
    }
    return result;
}

void configure_trace(krabs::user_trace& trace) {
    SYSTEM_INFO system_info{};
    ::GetSystemInfo(&system_info);
    const ULONG cores = system_info.dwNumberOfProcessors == 0 ? 1 : system_info.dwNumberOfProcessors;

    EVENT_TRACE_PROPERTIES properties{};
    properties.BufferSize = 256;                          // KB / buffer
    properties.MinimumBuffers = std::max<ULONG>(16, cores * 2);
    properties.MaximumBuffers = std::max<ULONG>(128, cores * 16);
    properties.FlushTimer = 1;                            // 秒
    // LogFileMode 留 0: krabs 以实时模式打开, 不按处理器拆缓冲。
    trace.set_trace_properties(&properties);
}

std::string wide_to_utf8(const std::wstring& text) {
    if (text.empty()) {
        return {};
    }
    const int needed = ::WideCharToMultiByte(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                                              nullptr, 0, nullptr, nullptr);
    std::string out(static_cast<std::size_t>(needed > 0 ? needed : 0), '\0');
    if (needed > 0) {
        ::WideCharToMultiByte(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                              out.data(), needed, nullptr, nullptr);
    }
    return out;
}

IpAddress convert_ip(const krabs::ip_address& address) {
    if (address.is_ipv6) {
        std::array<std::uint8_t, 16> bytes{};
        std::memcpy(bytes.data(), address.v6, bytes.size());
        return IpAddress::from_v6_bytes(bytes);
    }
    std::array<std::uint8_t, 4> bytes{};
    std::memcpy(bytes.data(), &address.v4, bytes.size());
    return IpAddress::from_v4_bytes(bytes);
}

std::string make_session_id() {
    GUID guid{};
    const HRESULT hr = ::CoCreateGuid(&guid);
    if (FAILED(hr)) {
        return "unknown-session";
    }
    wchar_t buffer[64]{};
    ::swprintf_s(buffer, L"%08lX-%04X-%04X-%02X%02X-%02X%02X%02X%02X%02X%02X",
                 static_cast<unsigned long>(guid.Data1), guid.Data2, guid.Data3,
                 guid.Data4[0], guid.Data4[1], guid.Data4[2], guid.Data4[3],
                 guid.Data4[4], guid.Data4[5], guid.Data4[6], guid.Data4[7]);
    return wide_to_utf8(buffer);
}

class KrabsPropertyReader final : public IEventPropertyReader {
public:
    explicit KrabsPropertyReader(krabs::parser& parser) : parser_(parser) {}

    [[nodiscard]] bool try_get_u32(const std::wstring_view name, std::uint32_t& out) const override {
        return parser_.try_parse<std::uint32_t>(name, out);
    }
    [[nodiscard]] bool try_get_u64(const std::wstring_view name, std::uint64_t& out) const override {
        return parser_.try_parse<std::uint64_t>(name, out);
    }
    [[nodiscard]] bool try_get_ip(const std::wstring_view name, IpAddress& out) const override {
        out = convert_ip(parser_.parse<krabs::ip_address>(name));
        return true;
    }

private:
    krabs::parser& parser_;
};

}  // namespace

std::optional<EventRecord> parse_event_record(const std::uint16_t event_id,
                                              const IEventPropertyReader& reader) {
    const auto kind = map_event_id(event_id);
    if (!kind) {
        return std::nullopt;
    }
    EventRecord event;
    event.event_id = event_id;
    std::uint32_t size32 = 0;
    if (reader.try_get_u32(L"size", size32)) {
        event.has_size_u32 = true;
        event.size_u32 = size32;
    } else {
        std::uint64_t size64 = 0;
        if (!reader.try_get_u64(L"size", size64)) {
            return std::nullopt;
        }
        event.has_size_u64 = true;
        event.size_u64 = size64;
    }
    const std::wstring_view peer_field =
        peer_field_name(kind->transport, kind->direction) == "daddr" ? L"daddr" : L"saddr";
    if (!reader.try_get_ip(peer_field, event.peer)) {
        return std::nullopt;
    }
    return event;
}

struct EtwSession::Impl {
    std::unique_ptr<krabs::user_trace> trace;
    std::unique_ptr<krabs::provider<>> provider;
};

EtwSession::EtwSession(std::wstring session_name)
    : impl_(std::make_unique<Impl>()), session_name_(std::move(session_name)) {}

EtwSession::~EtwSession() {
    stop();
}

bool EtwSession::start() {
    last_error_.clear();
    try {
        // 保守默认: 已有同名会话就拒绝, 绝不静默停掉别人的会话。
        const SessionStatus preflight = query_session_stats(session_name_);
        if (preflight.exists) {
            last_error_ = "ETW session already exists: " + wide_to_utf8(session_name_) +
                          "; stop it explicitly before retrying";
            return false;
        }
        if (preflight.query_status != ERROR_WMI_INSTANCE_NOT_FOUND) {
            last_error_ = "ETW session preflight failed, status=" + std::to_string(preflight.query_status);
            return false;
        }

        impl_->provider = std::make_unique<krabs::provider<>>(krabs::guid(kNetworkProviderGuid));
        impl_->provider->any(std::numeric_limits<ULONGLONG>::max());
        impl_->provider->level(5);

        krabs::event_filter network_filter(std::vector<unsigned short>{10, 11, 26, 27, 42, 43, 58, 59});
        network_filter.add_on_event_callback(
            [this](const EVENT_RECORD& record, const krabs::trace_context& context) {
                on_event(record, context);
            });
        impl_->provider->add_filter(network_filter);
        impl_->provider->add_on_error_callback(
            [this](const EVENT_RECORD&, const std::string&) {
                accumulator_.add_parse_failures(1);
            });

        impl_->trace = std::make_unique<krabs::user_trace>(session_name_);
        configure_trace(*impl_->trace);
        impl_->trace->enable(*impl_->provider);
        impl_->trace->open();
        open_ = true;
        return true;
    } catch (const std::exception& ex) {
        last_error_ = std::string("ETW start failed: ") + ex.what();
        open_ = false;
        return false;
    } catch (...) {
        last_error_ = "ETW start failed with unknown exception";
        open_ = false;
        return false;
    }
}

void EtwSession::on_event(const EVENT_RECORD& record, const krabs::trace_context& context) {
    const std::uint16_t event_id = record.EventHeader.EventDescriptor.Id;
    if (!map_event_id(event_id)) {
        return;
    }
    try {
        krabs::schema schema(record, context.schema_locator);
        krabs::parser parser(schema);
        KrabsPropertyReader reader(parser);
        const auto event = parse_event_record(event_id, reader);
        if (!event) {
            accumulator_.add_parse_failures(1);
            return;
        }
        accumulator_.record(*event);
    } catch (...) {
        accumulator_.add_parse_failures(1);
    }
}

void EtwSession::process() {
    if (!open_ || !impl_->trace) {
        return;
    }
    try {
        impl_->trace->process();
    } catch (const std::exception& ex) {
        last_error_ = std::string("ETW process failed: ") + ex.what();
    } catch (...) {
        last_error_ = "ETW process failed with unknown exception";
    }
}

void EtwSession::stop() {
    if (!open_ || !impl_->trace) {
        return;
    }
    try {
        impl_->trace->stop();
    } catch (...) {
        // 关闭路径不抛异常给服务控制管理器。
    }
    open_ = false;
}

SessionStatus EtwSession::query_status() const {
    return query_session_stats(session_name_);
}

std::string make_session_uuid() {
    return make_session_id();
}

}  // namespace gtm::collector
