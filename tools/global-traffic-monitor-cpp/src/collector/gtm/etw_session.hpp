// krabsetw 实时 ETW 会话适配。
#pragma once

#include <memory>
#include <optional>
#include <string>
#include <string_view>

// EVENT_RECORD / krabs::trace_context 的完整定义, 供 krabsetw 头使用。
// winsock2.h 先于 windows.h, 避免 krabs / iphlpapi 与 winsock.h 冲突。
#include <winsock2.h>
#include <windows.h>
#include <evntcons.h>

#include "gtm/events.hpp"
#include "gtm/platform.hpp"

namespace krabs {
struct trace_context;
}

namespace gtm::collector {

// 生成一次性的会话标识(服务重启即变化, 供编排层识别缺口窗口)。
[[nodiscard]] std::string make_session_uuid();

// ETW 属性读取接口: 把 EVENT_RECORD 映射逻辑与 krabs::parser 解耦, 供单测注入。
class IEventPropertyReader {
public:
    virtual ~IEventPropertyReader() = default;
    [[nodiscard]] virtual bool try_get_u32(std::wstring_view name, std::uint32_t& out) const = 0;
    [[nodiscard]] virtual bool try_get_u64(std::wstring_view name, std::uint64_t& out) const = 0;
    [[nodiscard]] virtual bool try_get_ip(std::wstring_view name, IpAddress& out) const = 0;
};

// 按事件号选大小属性(u32 优先, 否则 u64)与对端字段, 生成 EventRecord;
// size 与对端任一缺失返回 nullopt(调用方计 parse_failures)。未知事件号返回 nullopt 但不计解析失败。
[[nodiscard]] std::optional<EventRecord> parse_event_record(std::uint16_t event_id,
                                                            const IEventPropertyReader& reader);

class EtwSession final : public IEtwSession {
public:
    explicit EtwSession(std::wstring session_name = std::wstring(kEtwSessionName));
    ~EtwSession() override;

    bool start() override;
    void stop() override;
    void process() override;
    [[nodiscard]] Accumulator& accumulator() noexcept override { return accumulator_; }
    [[nodiscard]] SessionStatus query_status() const override;
    [[nodiscard]] std::string last_error() const override { return last_error_; }

private:
    struct Impl;
    void on_event(const EVENT_RECORD& record, const krabs::trace_context& context);

    std::unique_ptr<Impl> impl_;
    Accumulator accumulator_;
    std::wstring session_name_;
    std::string last_error_;
    bool open_ = false;
};

}  // namespace gtm::collector
