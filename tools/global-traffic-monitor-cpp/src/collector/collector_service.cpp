#include "gtm/collector_service.hpp"

#include <utility>

namespace gtm::collector {

CollectorService::CollectorService(IEtwSession& etw,
                                   IAdapterPrefixes& adapters,
                                   IPipeServer& pipe,
                                   Accumulator& accumulator,
                                   std::string session_id,
                                   const std::uint64_t start_epoch_s)
    : etw_(etw),
      adapters_(adapters),
      pipe_(pipe),
      accumulator_(accumulator),
      session_id_(std::move(session_id)),
      start_epoch_s_(start_epoch_s) {}

bool CollectorService::start(std::string& error) {
    const AdapterPrefixReport report = adapters_.read();
    if (report.status != 0) {
        error = "GetAdaptersAddresses failed, status=" + std::to_string(report.status);
        return false;
    }
    {
        std::lock_guard<std::mutex> lock(mutex_);
        adapter_report_ = report;
        rebuild_table();
    }
    accumulator_.set_session(session_id_, start_epoch_s_);
    if (!etw_.start()) {
        error = etw_.last_error();
        return false;
    }
    refresh_lost();
    return true;
}

void CollectorService::rebuild_table() {
    LanTableConfig config;
    config.lan_prefixes = user_table_.lan_prefixes;
    config.not_lan_prefixes = user_table_.not_lan_prefixes;
    config.on_link_as_lan = user_table_.on_link_as_lan;
    config.min_prefix_v4 = user_table_.on_link_min_prefix_v4;
    config.min_prefix_v6 = user_table_.on_link_min_prefix_v6;
    if (user_table_.has_on_link_prefixes) {
        for (const std::string& text : user_table_.on_link_prefixes) {
            const auto cidr = parse_cidr(text);
            if (cidr) {
                config.on_link_prefixes.push_back(*cidr);
            }
        }
    } else {
        config.on_link_prefixes = adapter_report_.prefixes;
    }
    auto table = LanTable::built_in();
    const auto errors = table.apply(config);
    if (errors.empty()) {
        table_ = std::move(table);
        accumulator_.set_lan_table(table_);
    }
}

AdapterPrefixReport CollectorService::adapter_report() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return adapter_report_;
}

LanTable CollectorService::lan_table() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return table_;
}

std::vector<std::uint8_t> CollectorService::handle_frame(const Frame& frame) {
    switch (frame.type) {
    case MessageType::RequestSnapshot:
        if (!frame.payload.empty()) {
            return encode_frame(MessageType::Error, frame.request_id,
                                encode_error(ErrorCode::InvalidFrame, "snapshot request must have empty payload"));
        }
        return snapshot_frame(frame.request_id);
    case MessageType::SetLanTable: {
        const auto parsed = decode_set_lan_table(frame.payload);
        if (!parsed.ok) {
            return encode_frame(MessageType::Error, frame.request_id,
                                encode_error(parsed.error, parsed.message));
        }
        {
            std::lock_guard<std::mutex> lock(mutex_);
            user_table_ = parsed.payload;
            rebuild_table();
        }
        return encode_frame(MessageType::Ack, frame.request_id, encode_ack());
    }
    default:
        return encode_frame(MessageType::Error, frame.request_id,
                            encode_error(ErrorCode::UnexpectedType, "unexpected message type"));
    }
}

std::vector<std::uint8_t> CollectorService::snapshot_frame(const std::uint32_t request_id) {
    return encode_frame(MessageType::Snapshot, request_id, encode_snapshot(accumulator_.snapshot()));
}

void CollectorService::refresh_lost() {
    const auto status = etw_.query_status();
    if (status.query_status == 0) {
        accumulator_.set_lost(status.events_lost, status.buffers_lost);
    }
}

bool CollectorService::serve_one(ErrorReporter on_error, StopPredicate should_stop) {
    auto handler = [this](const Frame& frame) { return handle_frame(frame); };
    return pipe_.serve_one(std::move(handler), std::move(on_error), std::move(should_stop));
}

}  // namespace gtm::collector
