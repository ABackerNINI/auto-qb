#pragma once

#include <chrono>
#include <functional>
#include <map>
#include <mutex>
#include <string>
#include <tuple>
#include <vector>

#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/ops/module.hpp"

namespace auto_qb::app {

// 批量跳检 bulk_id ↔ web 命令 cmd_id 映射: 主循环钩子里轮询 ops 批量聚合,
// 落定后把聚合回执回写命令注册表, 随后回收映射(对齐 Python on_done -> finish_if_done)。
// HTTP 线程只 attach; 主循环线程 poll_and_complete 读写, 内部加锁。
class SkipBulkTracker {
public:
    void attach(const std::string& bulk_id, const std::string& cmd_id) {
        if (bulk_id.empty() || cmd_id.empty()) return;
        std::lock_guard<std::mutex> lk(mu_);
        entries_[bulk_id] = Entry{cmd_id, std::chrono::steady_clock::now()};
    }

    // 主循环调用: 遍历在途映射; settled 的批量聚合回执经 sink 回写注册表并回收;
    // 已淘汰/超时的映射回错误回执后回收。
    void poll_and_complete(
        const ops::OpsModule& ops,
        const std::function<void(const std::string& cmd_id, const contracts::WebJson& receipt,
                                 const std::string& error)>& sink) {
        std::vector<std::string> reap;
        std::vector<std::tuple<std::string, contracts::WebJson, std::string>> done;
        {
            const auto now = std::chrono::steady_clock::now();
            std::lock_guard<std::mutex> lk(mu_);
            for (const auto& [bulk_id, entry] : entries_) {
                const auto snap = ops.skip_bulk(bulk_id);
                if (!snap) {
                    done.emplace_back(entry.cmd_id, contracts::WebJson{{"ok", false}},
                                      "跳检批量回执已淘汰");
                    reap.push_back(bulk_id);
                    continue;
                }
                if (snap->settled) {
                    done.emplace_back(entry.cmd_id, receipt_json(*snap),
                                      snap->failed > 0 ? "批量跳检部分失败" : "");
                    reap.push_back(bulk_id);
                    continue;
                }
                if (now - entry.created_at > kTtl) {
                    done.emplace_back(entry.cmd_id, contracts::WebJson{{"ok", false}},
                                      "跳检批量回执超时");
                    reap.push_back(bulk_id);
                }
            }
            for (const auto& id : reap) entries_.erase(id);
        }
        for (const auto& [cmd_id, receipt, error] : done) {
            if (sink) sink(cmd_id, receipt, error);
        }
    }

private:
    struct Entry {
        std::string cmd_id;
        std::chrono::steady_clock::time_point created_at = std::chrono::steady_clock::now();
    };

    static constexpr auto kTtl = std::chrono::minutes(30);

    static contracts::WebJson receipt_json(const ops::OpsModule::SkipBulkSummary& snap) {
        contracts::WebJson results = contracts::WebJson::array();
        for (const auto& [hash, oc] : snap.results) {
            results.push_back({{"hash", hash},
                               {"ok", oc.ok},
                               {"phase", oc.phase},
                               {"result", oc.result}});
        }
        const bool all_ok = snap.failed == 0;
        contracts::WebJson truth = {
            {"results", std::move(results)},
            {"summary", {{"ok", snap.ok},
                         {"failed", snap.failed},
                         {"pending", snap.pending}}}};
        contracts::WebJson receipt{{"ok", all_ok},
                                   {"truth", std::move(truth)},
                                   {"http_status", all_ok ? 200 : 502}};
        if (!all_ok) receipt["error_code"] = "skip_partial_failed";
        return receipt;
    }

    std::mutex mu_;
    std::map<std::string, Entry> entries_;
};

}  // namespace auto_qb::app
