#pragma once

#include <chrono>
#include <functional>
#include <map>
#include <mutex>
#include <string>
#include <vector>

#include "auto_qb/contracts/ports.hpp"

namespace auto_qb::app {

// 自有写未回流登记表(对齐 Python store.own_writes / note_own_write): 停/起等状态轴写操作下发后,
// qB 快照要等下一轮真实同步才回流; 窗口期内校验类决策读到的 state 陈旧, 探针在 TTL 内判为待回流。
// TTL 10s 与 Python _OWN_WRITE_TTL 一致。
// 保守口径: 条目仅在探针查询时按 TTL 惰性逐出, 不做快照回流确认; 超 TTL 即不再判待回流,
// 过期条目留表待下次命中查询才清理(无后台定时清扫)。
class OwnWritePending {
public:
    using ClockFn = std::function<std::chrono::steady_clock::time_point()>;
    void set_clock(ClockFn clock) { clock_ = std::move(clock); }

    void note(const std::vector<contracts::TorrentId>& hashes) {
        std::lock_guard<std::mutex> lock(mu_);
        const auto now = clock_();
        for (const auto& h : hashes) if (!h.empty()) entries_[h] = now;
    }
    bool is_pending(const std::string& hash) {
        std::lock_guard<std::mutex> lock(mu_);
        const auto now = clock_();
        const auto it = entries_.find(hash);
        if (it == entries_.end()) return false;
        if (now - it->second > std::chrono::seconds(10)) { entries_.erase(it); return false; }
        return true;
    }

private:
    std::mutex mu_;
    ClockFn clock_ = [] { return std::chrono::steady_clock::now(); };
    std::map<std::string, std::chrono::steady_clock::time_point> entries_;
};

// 写动作装饰器: 停/起登记进自有写登记表; WriteActionsPort 全部可覆写方法(纯虚 + 非纯虚)
// 一律原样委托 base_, 不得落到端口默认体(否则规则 reannounce/单种限速/熔断限速/全局限速静默失效)。
// 新增端口虚方法时必须在此补一条转发, 防回归测试覆盖全部端口方法。
class RecordingWrites : public contracts::WriteActionsPort {
public:
    RecordingWrites(contracts::WriteActionsPort& base, OwnWritePending& pending)
        : base_(base), pending_(pending) {}

    contracts::WriteReceipt add_tags(const std::vector<contracts::TorrentId>& h,
                                     const std::vector<std::string>& tags, bool dry) override {
        return base_.add_tags(h, tags, dry);
    }
    contracts::WriteReceipt remove_tags(const std::vector<contracts::TorrentId>& h,
                                        const std::vector<std::string>& tags, bool dry) override {
        return base_.remove_tags(h, tags, dry);
    }
    contracts::WriteReceipt delete_tags(const std::vector<std::string>& tags, bool dry) override {
        return base_.delete_tags(tags, dry);
    }
    contracts::WriteReceipt create_category(const std::string& category, bool dry) override {
        return base_.create_category(category, dry);
    }
    contracts::WriteReceipt set_category(const std::vector<contracts::TorrentId>& h,
                                         const std::string& category, bool dry) override {
        return base_.set_category(h, category, dry);
    }
    contracts::WriteReceipt pause_torrents(const std::vector<contracts::TorrentId>& h, bool dry) override {
        auto receipt = base_.pause_torrents(h, dry);
        if (receipt.ok()) pending_.note(h);  // 失败回执不留陈旧 own-write 待回流条目
        return receipt;
    }
    contracts::WriteReceipt resume_torrents(const std::vector<contracts::TorrentId>& h, bool dry) override {
        auto receipt = base_.resume_torrents(h, dry);
        if (receipt.ok()) pending_.note(h);
        return receipt;
    }
    contracts::WriteReceipt set_location(const std::vector<contracts::TorrentId>& h,
                                         const std::string& location, bool dry) override {
        return base_.set_location(h, location, dry);
    }
    contracts::WriteReceipt delete_torrents(const std::vector<contracts::TorrentId>& h,
                                            bool delete_files, bool dry) override {
        return base_.delete_torrents(h, delete_files, dry);
    }
    contracts::WriteReceipt reannounce_torrents(const std::vector<contracts::TorrentId>& h,
                                                bool dry) override {
        return base_.reannounce_torrents(h, dry);
    }
    contracts::WriteReceipt set_upload_limit(const std::vector<contracts::TorrentId>& h,
                                             int bytes_per_second, bool dry) override {
        return base_.set_upload_limit(h, bytes_per_second, dry);
    }
    contracts::WriteReceipt set_download_limit(const std::vector<contracts::TorrentId>& h,
                                               int bytes_per_second, bool dry) override {
        return base_.set_download_limit(h, bytes_per_second, dry);
    }
    contracts::WriteReceipt set_global_speed_limits(
        const contracts::GlobalSpeedWriteRequest& request, bool dry) override {
        return base_.set_global_speed_limits(request, dry);
    }

private:
    contracts::WriteActionsPort& base_;
    OwnWritePending& pending_;
};

}  // namespace auto_qb::app
