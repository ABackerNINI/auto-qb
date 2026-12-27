// 采集服务核心: 把 ETW / 直连前缀 / 管道 / 分桶装配起来。
// 全部平台能力经接口注入, 可直接用替身单测。
#pragma once

#include <cstdint>
#include <mutex>
#include <string>
#include <vector>

#include "gtm/events.hpp"
#include "gtm/lan_table.hpp"
#include "gtm/pipe_protocol.hpp"
#include "gtm/platform.hpp"

namespace gtm::collector {

class CollectorService {
public:
    CollectorService(IEtwSession& etw,
                     IAdapterPrefixes& adapters,
                     IPipeServer& pipe,
                     Accumulator& accumulator,
                     std::string session_id,
                     std::uint64_t start_epoch_s);

    // 汇总直连前缀 -> 装配内置表 -> 设定会话标识 -> 启动 ETW。
    [[nodiscard]] bool start(std::string& error);

    // 处理一帧请求, 返回完整响应帧(含同 request_id)。
    [[nodiscard]] std::vector<std::uint8_t> handle_frame(const Frame& frame);

    // 从 ControlTraceW 读 EventsLost / RealTimeBuffersLost 更新累计计数。
    void refresh_lost();

    [[nodiscard]] bool serve_one(ErrorReporter on_error, StopPredicate should_stop);
    [[nodiscard]] std::vector<std::uint8_t> snapshot_frame(std::uint32_t request_id);
    // 返回受 mutex_ 保护成员的副本, 避免解锁后并发重建导致数据竞争。
    [[nodiscard]] AdapterPrefixReport adapter_report() const;
    [[nodiscard]] LanTable lan_table() const;

private:
    void rebuild_table();

    IEtwSession& etw_;
    IAdapterPrefixes& adapters_;
    IPipeServer& pipe_;
    Accumulator& accumulator_;
    std::string session_id_;
    std::uint64_t start_epoch_s_ = 0;

    mutable std::mutex mutex_;
    AdapterPrefixReport adapter_report_{};
    LanTablePayload user_table_{};
    LanTable table_ = LanTable::built_in();
};

}  // namespace gtm::collector
