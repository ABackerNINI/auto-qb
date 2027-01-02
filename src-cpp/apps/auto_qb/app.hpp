#pragma once

#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <atomic>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <string>
#include <utility>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/hr/resolve.hpp"
#include "auto_qb/relocate/module.hpp"

namespace auto_qb::state_ledger {
class StateLedger;
}

namespace auto_qb::speed_policy {
class SpeedCurveStateSlice;
}

namespace auto_qb::fuse {
class FuseStateSlice;
}

namespace auto_qb::transfer {
class TransferDownloaderPort;
class TransferStateSlice;
struct TransferBatchResult;
}  // namespace auto_qb::transfer

namespace auto_qb::contracts {
struct TransferTargetView;
struct TrafficSnapshotView;
}

namespace auto_qb::grouping {
class GroupingModule;
}

namespace auto_qb::torrent_store {
class TorrentStore;
}

namespace auto_qb::sync_pipeline {
class SyncPipeline;
class StageBoard;
}

namespace auto_qb::notify {
class NotifyModule;
}

namespace auto_qb::qb_client {
class QbClient;
}

namespace auto_qb::webui {
class WebuiModule;
}

namespace auto_qb::app {

// Injection seam for run_app's live qB alt-speed reads (app.cpp composition
// root wiring, covered by unit tests without a real qB server).
struct AppWebSpeedReadPort {
    virtual ~AppWebSpeedReadPort() = default;
    virtual std::optional<int> speed_limits_mode() = 0;
    virtual std::optional<std::pair<std::int64_t, std::int64_t>>
    alt_speed_limits_kib() = 0;
    // Live qB global (main) speed limits in KiB/s (upload, download).
    // Missing/unavailable yields nullopt; the read closure treats any missing
    // read as the whole group unavailable (Python all-or-nothing).
    virtual std::optional<std::pair<std::int64_t, std::int64_t>>
    global_speed_limits_kib() = 0;
};

// Composition-root adapters from a real QbClient; also exercised directly by
// tests against a local httplib stub so the wiring cannot silently drift.
std::unique_ptr<AppWebSpeedReadPort> make_qb_app_web_speed_port(
    qb_client::QbClient& qb);
std::function<contracts::WebJson()> make_qb_server_state_reader(
    qb_client::QbClient& qb);

// L2 结构级变更判据(对齐 Python rules_mod._rebuild_needed): rules 段 + tracker 绑定三元组 +
// runtime.interval + delete_tags + delete_tags_if_has_no_torrents + global_speed_limit_curve。
// 其余段(web/notify/traffic/...)运行时现读, 返回 false。供配置提交点决定是否发 queue_rebuilt。
[[nodiscard]] bool config_structural_rebuild_needed(const contracts::ConfigView& old_cfg,
                                                   const contracts::ConfigView& next_cfg);

// /api/config/schema levels.claimed_sections 的生产认领表: 按装配序聚合各模块 config_claim()
// 为 section -> [模块名] 数组（单一来源在模块侧声明）。模块名用 C++ 模块名
// （platform/speed_policy/traffic_monitor 对应 Python 的 logging/speed_curve/traffic_snapshot+qb_traffic）。
contracts::WebJson production_claimed_config_sections();

// 配置提交落点(从 run_app 闭包抽出, 供真链路单测): 截 old → 换 loaded.config → 刷新
// live_config 原子位/web 视图/读模型失效 → 结构级谓词为真则经 post 投递器在任务线发
// queue_rebuilt(先换配置后 emit, 对齐 Python 先重建后 emit)。post 为空(--once 无投递器):
// 不崩、不发。updated 为空属回滚/失败, processor 在回调前已 early return, 本函数不被调用。
void apply_config_updated_commit(
    std::shared_ptr<const contracts::ConfigView>& loaded_config,
    std::shared_ptr<const contracts::ConfigView> updated,
    std::atomic<std::shared_ptr<const contracts::ConfigView>>* live_config,
    webui::WebuiModule* web,
    contracts::WebReadModelPort* web_read_model,
    sync_pipeline::StageBoard& board,
    const std::function<void(std::function<void()>)>& post);

// Fills alt_on / alt_current on a /api/speed/mode payload from live qB reads.
// Any failure or missing value leaves both fields null (never fabricated).
contracts::WebJson apply_live_alt_speed(contracts::WebJson speed,
                                        AppWebSpeedReadPort& qb);

// Projects the traffic snapshot onto the Python public_traffic_view shape for
// status.traffic (B8).  No usable snapshot / off source -> stale default tree.
contracts::WebJson project_traffic_view(
    const std::optional<contracts::TrafficSnapshotView>& snapshot,
    const contracts::ConfigView& config);

// B9: curve_enabled / curve_target from the traffic view (torrent_detail.py:
// traffic state non-empty/non-"disabled" counts as enabled; an explicitly
// disabled speed_policy config forces off).  Returns {enabled, target} where
// target is null when disabled, otherwise {upload_kib, download_kib} from the
// view's limit.target.
std::pair<bool, contracts::WebJson> speed_mode_curve(
    const contracts::WebJson& traffic_view,
    const contracts::ConfigView& config);

// Shows 文件清单兜底的内部结果(不进对外 HTTP 形状; Python shows 响应仅
// {list, unrecognized}, 无 pending 字段)。对齐 Python views_episodes._parse_show_member:
//  - pending=true : 数据源未覆盖该 hash(拉取失败)或清单为空 —— 保持名称侧分类,
//                    负缓存 TTL 后可重试, 不写成永久成功;
//  - pending=false : 数据源已覆盖且给出非空文件清单, 投影可 refine_with_files 展开。
struct ShowsFilesResult {
    bool pending = true;
    std::vector<std::string> files;
};

// Tracker 健康派生结果(对齐 Python record 的 tracker_error_msg /
// tracker_health_msg)。B1 最小读侧路径: 两者同取自当前 tracker 条目首条错误
// msg; 去抖疑似/已亮 TTL 状态机与周期预取泵未在本片接入(见交付边界说明)。
struct TrackerHealth {
    std::string error_msg;   // error_reason 原文(ERROR 态回退前)
    std::string health_msg;  // site_alert tracker_error 原文
};

// 追剧文件清单兜底缓存(run_app provider 内部使用; 单测可直接实例化并注入时钟)。
// 成功条目与 pending 条目(未覆盖/空清单/拉取失败)都有明确 TTL, 过期后按需重拉,
// 不再进程内永久驻留; 负缓存窗口内抑制对同一 hash 的重复串行 HTTP 拉取。
// 线程安全: 所有公共方法内部加锁; kMaxEntries 容量上限, 溢出按保存时间淘汰最旧。
struct ShowsFilesCache {
    struct Entry {
        bool pending = true;
        std::vector<std::string> files;
        std::chrono::steady_clock::time_point saved_at{};
    };

    // 容量上限(与原实现一致): 超出后淘汰保存时间最旧的条目。
    static constexpr std::size_t kMaxEntries = 4096;
    // TTL 同窗 60s: 成功(非空清单)与 pending(未覆盖/空清单/失败)同一窗口,
    // 过期即重拉; 负缓存窗口内抑制重复拉取, 窗口外放开重试。
    static constexpr auto kSuccessTtl = std::chrono::seconds(60);
    static constexpr auto kPendingTtl = std::chrono::seconds(60);

    mutable std::mutex mtx;
    std::map<std::string, Entry> entries;
    // 单飞在飞条目: 取数完成前后来者挂条件变量等待, 复用同一结果。
    struct Flight {
        std::mutex mtx;
        std::condition_variable cv;
        bool ready = false;
        ShowsFilesResult result;
    };
    std::map<std::string, std::shared_ptr<Flight>> inflight;
    // 可注入时钟: 单测推进假时钟断言过期重拉/重试; 生产默认 steady_clock::now()。
    std::function<std::chrono::steady_clock::time_point()> now =
        [] { return std::chrono::steady_clock::now(); };

    // 命中且未过期: 返回结果(pending=true 负缓存, pending=false 成功清单);
    // 未命中/已过期: 返回 nullopt, 调用方去拉取后经 store 回写。
    std::optional<ShowsFilesResult> lookup(const std::string& hash) {
        std::lock_guard<std::mutex> lock(mtx);
        const auto hit = lookup_locked(hash);
        return hit ? std::optional<ShowsFilesResult>(
                         ShowsFilesResult{hit->pending, hit->files})
                   : std::nullopt;
    }

    // 回写一条缓存: pending=true 记负缓存, pending=false 记非空成功清单。
    // 入参按值拷贝(回缓存留一份, 调用方结果可继续使用)。
    void store(const std::string& hash, ShowsFilesResult result) {
        std::lock_guard<std::mutex> lock(mtx);
        store_locked(hash, std::move(result));
    }

    // 单飞取数: 缓存命中直接返回; 在飞则等待复用; 否则注册 flight 后调 fetch()。
    // fetch 抛异常时落负缓存(pending), 异常不向外抛。
    ShowsFilesResult resolve(const std::string& hash,
                             const std::function<ShowsFilesResult()>& fetch) {
        std::unique_lock<std::mutex> lock(mtx);
        if (auto hit = lookup_locked(hash)) return ShowsFilesResult{hit->pending, hit->files};
        auto it = inflight.find(hash);
        if (it != inflight.end()) {
            auto flight = it->second;
            lock.unlock();
            std::unique_lock<std::mutex> flight_lock(flight->mtx);
            flight->cv.wait(flight_lock, [&] { return flight->ready; });
            return flight->result;
        }
        auto flight = std::make_shared<Flight>();
        inflight[hash] = flight;
        lock.unlock();

        ShowsFilesResult outcome;
        try {
            outcome = fetch();
        } catch (...) {
            outcome = {true, {}};
        }

        std::lock_guard<std::mutex> finish_lock(mtx);
        store_locked(hash, outcome);
        auto fi = inflight.find(hash);
        if (fi != inflight.end()) {
            {
                std::lock_guard<std::mutex> flight_lock(fi->second->mtx);
                fi->second->result = outcome;
                fi->second->ready = true;
            }
            fi->second->cv.notify_all();
            inflight.erase(fi);
        }
        return outcome;
    }

    // 测试观察面: 当前条目数 / 是否存在(锁内)。
    std::size_t size() const {
        std::lock_guard<std::mutex> lock(mtx);
        return entries.size();
    }
    bool contains(const std::string& hash) const {
        std::lock_guard<std::mutex> lock(mtx);
        return entries.count(hash) != 0;
    }

private:
    std::optional<Entry> lookup_locked(const std::string& hash) {
        const auto it = entries.find(hash);
        if (it == entries.end()) return std::nullopt;
        const auto ttl = it->second.pending ? kPendingTtl : kSuccessTtl;
        if (now() - it->second.saved_at >= ttl) {
            entries.erase(it);
            return std::nullopt;
        }
        return it->second;
    }

    void store_locked(const std::string& hash, ShowsFilesResult result) {
        Entry& entry = entries[hash];
        entry.pending = result.pending;
        entry.files = std::move(result.files);
        entry.saved_at = now();
        evict_oldest_locked();
    }

    void evict_oldest_locked() {
        if (entries.size() <= kMaxEntries) return;
        auto oldest = entries.end();
        for (auto it = entries.begin(); it != entries.end(); ++it) {
            if (oldest == entries.end() ||
                it->second.saved_at < oldest->second.saved_at) {
                oldest = it;
            }
        }
        entries.erase(oldest);
    }
};

// Tracker 健康惰性缓存(B1 tracker 健康读侧): 读模型投影按需逐 hash 拉取 /trackers
// 并派生首条错误 msg; 成功/负缓存分档 TTL, 容量上限, 可注入时钟(单测)。与
// ShowsFilesCache 同口径。负缓存(拉取失败/空清单)窗口内抑制重复 HTTP 拉取, 窗口外重试。
//
// 线程安全与并发: 所有公共方法内部加锁; 同一 hash 的在飞请求经单飞合并(in-flight
// flight), 并发首屏等待者复用首个取数结果, 不对同一 hash 重复打 qB。
//
// 边界(未在本片接入): 周期预取泵/去抖状态机未挂主循环; 取数仍发生在请求线程, 仅以
// 状态门控(只扫描活跃/error 桶) + TTL/负缓存 + 单飞压低请求量。成功条目沿用
// ERROR_REASON_TTL(300s), 健康态恢复后的亮灯清除可能滞后到 TTL 到期, 待状态机落地后对齐。
struct TrackerHealthCache {
    struct Entry {
        bool pending = true;
        TrackerHealth health;
        std::chrono::steady_clock::time_point saved_at{};
    };
    // 单飞在飞条目: 取数完成前后来者挂条件变量等待, 复用同一结果。
    struct Flight {
        std::mutex mtx;
        std::condition_variable cv;
        bool ready = false;
        TrackerHealth result;
        bool pending = false;
    };

    struct Outcome {
        TrackerHealth health;
        bool pending = true;
    };

    static constexpr std::size_t kMaxEntries = 4096;
    // 成功 TTL 对齐 Python ERROR_REASON_TTL(300s); 负缓存 30s 后重试。
    static constexpr auto kSuccessTtl = std::chrono::seconds(300);
    static constexpr auto kPendingTtl = std::chrono::seconds(30);

    mutable std::mutex mtx;
    std::map<std::string, Entry> entries;
    std::map<std::string, std::shared_ptr<Flight>> inflight;
    // 可注入时钟: 单测推进假时钟断言过期重拉/重试; 生产默认 steady_clock::now()。
    std::function<std::chrono::steady_clock::time_point()> now =
        [] { return std::chrono::steady_clock::now(); };

    std::optional<TrackerHealth> lookup(const std::string& hash) {
        std::lock_guard<std::mutex> lock(mtx);
        const auto hit = lookup_locked(hash);
        return hit ? std::optional<TrackerHealth>(hit->health) : std::nullopt;
    }

    void store(const std::string& hash, TrackerHealth health, bool pending) {
        std::lock_guard<std::mutex> lock(mtx);
        store_locked(hash, std::move(health), pending);
    }

    // 单飞取数: 缓存命中直接返回; 在飞则等待复用; 否则注册 flight 后调 fetch()。
    // fetch 抛异常时落负缓存(pending), 异常不向外抛。
    Outcome resolve(const std::string& hash, const std::function<Outcome()>& fetch) {
        std::unique_lock<std::mutex> lock(mtx);
        if (auto hit = lookup_locked(hash)) return Outcome{hit->health, hit->pending};
        auto it = inflight.find(hash);
        if (it != inflight.end()) {
            auto flight = it->second;
            lock.unlock();
            std::unique_lock<std::mutex> flight_lock(flight->mtx);
            flight->cv.wait(flight_lock, [&] { return flight->ready; });
            return Outcome{flight->result, flight->pending};
        }
        auto flight = std::make_shared<Flight>();
        inflight[hash] = flight;
        lock.unlock();

        Outcome outcome;
        try {
            outcome = fetch();
        } catch (...) {
            outcome = Outcome{{}, true};
        }

        std::lock_guard<std::mutex> finish_lock(mtx);
        store_locked(hash, outcome.health, outcome.pending);
        auto fi = inflight.find(hash);
        if (fi != inflight.end()) {
            {
                std::lock_guard<std::mutex> flight_lock(fi->second->mtx);
                fi->second->result = outcome.health;
                fi->second->pending = outcome.pending;
                fi->second->ready = true;
            }
            fi->second->cv.notify_all();
            inflight.erase(fi);
        }
        return outcome;
    }

    std::size_t size() const {
        std::lock_guard<std::mutex> lock(mtx);
        return entries.size();
    }

private:
    std::optional<Entry> lookup_locked(const std::string& hash) {
        const auto it = entries.find(hash);
        if (it == entries.end()) return std::nullopt;
        const auto ttl = it->second.pending ? kPendingTtl : kSuccessTtl;
        if (now() - it->second.saved_at >= ttl) {
            entries.erase(it);
            return std::nullopt;
        }
        return it->second;
    }

    void store_locked(const std::string& hash, TrackerHealth health, bool pending) {
        Entry& entry = entries[hash];
        entry.pending = pending;
        entry.health = std::move(health);
        entry.saved_at = now();
        evict_oldest_locked();
    }

    void evict_oldest_locked() {
        if (entries.size() <= kMaxEntries) return;
        auto oldest = entries.end();
        for (auto it = entries.begin(); it != entries.end(); ++it) {
            if (oldest == entries.end() ||
                it->second.saved_at < oldest->second.saved_at) {
                oldest = it;
            }
        }
        entries.erase(oldest);
    }
};

// B4 全局分类/标签定义惰性缓存: 对齐 Python store.all_categories/all_tags + RoCache 语义 ——
// 首取才调 provider, 之后读缓存; 2s TTL 兜底(对齐 Python RoCache.ttl=2.0s), 定义类写命令
// 后经 invalidate() 即时重建。provider 抛异常时回退 fallback 且不落缓存(失败不污染定义列表),
// 成功(含空列表)才缓存。
template <class T>
struct LazyDefinitionCache {
    // 与 Python RoCache 同名短窗一致(秒); 定义写命令另走显式 invalidate 即时失效。
    static constexpr double kTtlSeconds = 2.0;
    mutable std::mutex mtx;
    std::optional<T> cached;
    std::chrono::steady_clock::time_point cached_at;

    T resolve(const std::function<T()>& fetch, const T& fallback) {
        std::lock_guard<std::mutex> lock(mtx);
        if (cached) {
            const auto age = std::chrono::duration<double>(
                std::chrono::steady_clock::now() - cached_at).count();
            if (age < kTtlSeconds) return *cached;
            cached.reset();  // TTL 过期, 下一拍重取。
        }
        T result;
        try {
            result = fetch();
        } catch (...) {
            return fallback;
        }
        cached = std::move(result);
        cached_at = std::chrono::steady_clock::now();
        return *cached;
    }

    void invalidate() {
        std::lock_guard<std::mutex> lock(mtx);
        cached.reset();
    }

    bool has_cached() const {
        std::lock_guard<std::mutex> lock(mtx);
        return cached.has_value();
    }
};

struct AppWebReadModelDeps {
    std::function<std::size_t()> torrent_count;
    std::function<std::int64_t()> search_revision;
    std::function<std::int64_t()> state_revision;
    std::function<contracts::WebJson()> groups;
    std::function<contracts::WebJson()> torrents;
    std::function<contracts::WebJson()> category_definitions;
    std::function<contracts::WebJson()> tag_definitions;
    // B4 分类/标签定义缓存写后失效: 定义类写命令成功后回调, 清空按需拉取的 qB 定义缓存;
    // 空 hook = 无缓存可清。对齐 Python store.invalidate_categories/invalidate_tags。
    std::function<void()> invalidate_definition_caches;
    std::function<contracts::WebJson()> speed_mode;
    std::function<contracts::WebJson()> server_state;
    // Projected traffic view (Python `public_traffic_view` shape) attached to
    // `status.traffic` on /api/status and every /api/state route.  Leave empty
    // for read-model-only tests: the status then keeps the legacy empty object
    // fallback instead of fabricating a snapshot.
    std::function<contracts::WebJson()> traffic_view;
    // Typed store rows behind the snapshot's `torrents`/`groups` (plan
    // cpp-acceptance-perf B1).  When set, every read takes one store
    // snapshot, derives `torrent_count`/`groups`/`torrents` from it (those
    // three hooks are then not consulted) and hands it out together with the
    // DOM.  Leave empty for DOM-only deps: the read model then publishes no
    // typed rows and /api/state takes the DOM path.
    std::function<std::shared_ptr<const contracts::Snapshot>()> store_snapshot;
    // Optional per-torrent file-list provider for the shows file-list fallback
    // (tvshows.refine_with_files).  Given a torrent hash, returns a
    // ShowsFilesResult: pending=false with non-empty files refines the name-side
    // parse; pending=true (data source uncovered / empty list / fetch failure)
    // keeps the name-side result and is retried after the negative-cache TTL,
    // mirroring views_episodes._parse_show_member.  Left empty for tests /
    // DOM-only deps: shows then keep the name-side parse with no pending record.
    std::function<ShowsFilesResult(const std::string& hash)> files_for_hash;
    // Optional immutable HR site judgement views, keyed by tracker entry name,
    // built once per snapshot (each bound site file read exactly once through
    // the HR module).  Left empty / null for read-model-only tests: HR rows
    // then fall back to the local judgement with no site evidence.
    std::function<std::shared_ptr<const std::map<std::string, hr::HrSiteView>>()>
        hr_site_views;
    // Optional per-torrent tracker health provider (B1 tracker 健康读侧接通):
    // 对单条记录返回首条非空错误状态 tracker 条目原文, 供 error_reason 原文分支与
    // site_alert 的 tracker_error 分支消费。Left empty for tests / DOM-only
    // deps: rows then fall back to the fixed "错误" reason and no tracker_error
    // alert, matching the pre-B1 behavior.
    std::function<TrackerHealth(const contracts::Torrent& torrent)>
        tracker_health;
    // Optional per-torrent relocate 标注 provider (B3 relocate 读侧): 给定记录返回
    // relocate 片段(无 job 返回 null WebJson)。空 hook = 成员行 relocate 全部 null。
    // foreign 通知账/完整 Job 字段(alias/origin/resume 等)本片未实现, 缺省诚实落 null。
    std::function<contracts::WebJson(const contracts::Torrent& torrent)>
        relocate_annotation;
    // Optional generation flag: 本快照是否为启动首轮提前发布的 provisional 基础代(对齐 Python
    // site_provisional)。空 hook = false(后代正常发布口径)。标志仅如实透传, 站点名推断/告警清空/
    // full rebuild 触发链路不在此缝。
    std::function<bool()> site_provisional;
    // Optional grouping module index (real file_map 分组事实源). 非空时投影组键/成员优先读模块
    // key_of_member; 缺位/未分配回落快照近似键。空 = 纯快照投影(测试/DOM 路径)。
    grouping::GroupingModule* grouping = nullptr;
};

std::shared_ptr<contracts::WebReadModelPort> create_app_web_read_model(
    std::string config_path,
    std::shared_ptr<const contracts::ConfigView> config,
    torrent_store::TorrentStore& store,
    sync_pipeline::SyncPipeline& sync,
    std::function<contracts::WebJson()> speed_mode = {});

std::shared_ptr<contracts::WebReadModelPort> create_app_web_read_model(
    std::string config_path,
    std::shared_ptr<const contracts::ConfigView> config,
    AppWebReadModelDeps deps);

struct WebCommandProcessResult {
    contracts::WebJson result;
    std::string error;
    int http_status = 200;
    std::string error_code;
};

contracts::WebJson torrent_to_web_json(
    const contracts::Torrent& torrent,
    const std::vector<contracts::TrackerConfigView>* confs = nullptr,
    const std::map<std::string, hr::HrSiteView>* views = nullptr);

// 从 tracker 条目列表派生首条非空错误状态 msg(对齐 Python _fetch_tracker_error):
// 虚拟条目跳过, 错误状态集(4/5/6)且 msg strip 非空即返回; 取不到返回空串。供单测与
// 读模型投影共用同一口径。
std::string tracker_error_msg_from_entries(
    const std::vector<contracts::TrackerEntry>& entries);

// 单条记录的 tracker 健康行片段(B1): 与成员行同一口径派生 error_reason 与
// site_alert/site_alert_msg 三元组; webui 模块经 health_fragment_projection 回写。
contracts::WebJson project_tracker_health_fragment(
    const contracts::Torrent& torrent,
    const std::vector<contracts::TrackerConfigView>& confs,
    const TrackerHealth* health);

// Tracker 健康扫描桶门控(B1): error 态(除 missingFiles) + seeding/downloading/checking;
// 其余状态不触发 /trackers 拉取。对齐 Python refresh_tracker_health 扫描范围。
bool should_observe_tracker_health(const contracts::Torrent& torrent);

// B3 relocate 成员标注片段: 把 RelocateJob 已有字段投影到 Python member_relocate 形状;
// 未实现字段(alias/armed_at/resume_*/finalize/foreign 账)诚实落空/0/[]/false; origin 缺省
// 对齐 Python "unknown"。
contracts::WebJson project_relocate_fragment(
    const relocate::RelocateJob& job, const std::string& torrent_hash);

// R6b relocate 行级标注统一解析口径(对齐 Python views.py::_relocate_member):
// job 成员命中优先(成员标注面); 未命中回落 foreign notified 账 —— 仅配置闸开启且
// kind ∈ {B, mismatch} 出 foreign_member 同形片段(A 由 job 面接管, null 模块/无条目/
// 闸关闭/类别不呈现一律 null)。foreign_enabled 对齐 Python `relocate.enabled` 闸。
contracts::WebJson project_relocate_projection(
    relocate::RelocateModule* relocate, const contracts::Torrent& torrent,
    bool foreign_enabled);

// B4 定义合并纯函数(可测): store/maindata 派生为基底, qB 定义惰性补充。
// 分类: 同名以 qB 非空 save_path 覆盖基底, qB 空路径保留基底; 标签: 并集去重, 空 tag 丢弃。
contracts::WebJson merge_qb_categories(
    contracts::WebJson store_categories,
    const std::map<std::string, std::string>& qb_categories);
contracts::WebJson merge_qb_tags(
    std::set<std::string> store_tags, const std::vector<std::string>& qb_tags);

// 单条记录的 HR 判定结果(对齐 Python record.py 本地口径 + 站点侧 hr_check 判定链)。
struct HrMemberVerdict {
    bool has_rule = false;      // 匹配站点且配了 hr 段
    bool excluded = false;      // 命中排除表(tag/category)
    std::string excluded_by;    // "" / "tag" / "category" / "tag+category"
    bool triggered = false;     // 本地触发条件达成
    bool satisfied = false;     // 本地达标线达成(站点结论优先)
    std::int64_t req_total_time = 0;
    double req_ratio = 0.0;
    // 站点侧判定结果; nullopt = 站点未接入/无证据(回退本地口径)。
    std::optional<hr::HrJudgement> judged;
    // 模板展开后的打标/分类文本(对齐 views.py hr_tag/hr_tag_done/...)。
    std::string hr_tag;
    std::string hr_tag_done;
    std::string hr_category;
    std::string hr_category_done;
};

// 对单条记录按匹配站点配置计算 HR 判定; 无匹配站点/未配 hr 段时全 false。
// views 为空指针时站点证据缺席, 判定回退本地口径。
HrMemberVerdict evaluate_member_hr(
    const contracts::Torrent& torrent,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::map<std::string, hr::HrSiteView>* views = nullptr);

// 把 HR 判定结果展开到行/详情的 21 个 hr_* 字段(成员行与详情路径共用同一口径)。
inline void project_hr_fields(contracts::WebJson& item, const HrMemberVerdict& v) {
    item["hr_tag"] = v.hr_tag;
    item["hr_tag_done"] = v.hr_tag_done;
    item["hr_category"] = v.hr_category;
    item["hr_category_done"] = v.hr_category_done;
    item["hr_triggered"] = v.triggered;
    item["hr_satisfied"] = v.satisfied;
    item["hr_excluded"] = v.excluded;
    item["hr_excluded_by"] = v.excluded_by;
    item["hr_req_time"] = v.req_total_time;
    item["hr_req_ratio"] = v.req_ratio;

    if (v.judged.has_value()) {
        const auto& j = *v.judged;
        item["hr_state"] = hr::hr_identity_value(j.identity);
        item["hr_state_text"] = j.state_text();
        item["hr_reason"] = j.reason;
    } else {
        item["hr_state"] = "";
        item["hr_state_text"] = "";
        item["hr_reason"] = "";
    }

    const auto put_long = [](contracts::WebJson& it, const char* key,
                             const std::optional<long long>& val) {
        if (val.has_value()) it[key] = *val;
        else it[key] = "";
    };
    const auto put_ratio = [](contracts::WebJson& it, const char* key,
                              const std::optional<double>& val) {
        if (val.has_value()) it[key] = *val;
        else it[key] = "";
    };

    if (!v.has_rule || v.excluded) {
        // 无 HR 规则(对齐 views.py hr is None 全空)或排除态: safety 与站点字段短路为空。
        item["hr_safety"] = "";
        item["hr_safety_text"] = "";
        item["hr_safety_src"] = "";
        item["hr_site_lane"] = "";
        item["hr_site_need"] = "";
        item["hr_site_remain"] = "";
        item["hr_site_ratio"] = "";
        item["hr_site_dl"] = "";
    } else {
        const auto safety = hr::safety_display(
            v.judged.has_value() ? &*v.judged : nullptr, v.triggered, v.satisfied);
        item["hr_safety"] = safety.safety;
        item["hr_safety_text"] = safety.text;
        item["hr_safety_src"] = safety.src;
        if (v.judged.has_value() && v.judged->facts.has_value()) {
            const auto& f = *v.judged->facts;
            item["hr_site_lane"] = f.lane;
            put_long(item, "hr_site_need", f.need_seed_seconds);
            put_long(item, "hr_site_remain", f.remain_seconds);
            put_ratio(item, "hr_site_ratio", f.ratio);
            put_long(item, "hr_site_dl", f.downloaded_bytes);
        } else {
            item["hr_site_lane"] = "";
            item["hr_site_need"] = "";
            item["hr_site_remain"] = "";
            item["hr_site_ratio"] = "";
            item["hr_site_dl"] = "";
        }
    }
}

// 测试/参考实现复用：从存储快照派生 groups/singles/torrents 行（与 /api/state
// DOM 投影同一路径）。返回对象键：groups / singles / torrents。
contracts::WebJson project_web_rows(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs);

// provider 注入测试缝: 与 /api/state 读模型同一 project_snapshot 路径, 可选 tracker 健康
// provider; 缺省(nullptr)保持固定回落。
contracts::WebJson project_web_rows(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::function<TrackerHealth(const contracts::Torrent& torrent)>&
        health_provider);

// B3 provider 注入测试缝: 可选 relocate 标注 provider; 缺省(nullptr)成员行 relocate 落 null。
contracts::WebJson project_web_rows(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::function<contracts::WebJson(const contracts::Torrent& torrent)>&
        relocate_provider);

// 测试/参考实现复用：从存储快照派生追剧视图（与 build_snapshot 同一聚合路径）。
// 返回 {"list": [剧行], "unrecognized": [hash...]}；files_for_hash 可选，注入后
// 季包/无标记成员经 tvshows.refine_with_files 做文件清单兜底；缺省保持名称侧解析。
// pending_hashes 可选出参：记录被文件兜底判定为 pending（未覆盖/空清单）的 hash，
// 仅内部观察用，不写进对外 HTTP 形状。
contracts::WebJson project_shows_view(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs,
    const std::function<ShowsFilesResult(const std::string& hash)>& files_for_hash = {},
    std::vector<std::string>* pending_hashes = nullptr);

using ConfigUpdatedCallback =
    std::function<void(const std::shared_ptr<const contracts::ConfigView>&)>;

class WebCommandProcessor {
public:
    WebCommandProcessor(
        std::shared_ptr<const contracts::ConfigView> initial_config,
        notify::NotifyModule* notify,
        webui::WebuiModule* web,
        std::string config_path = {},
        std::string backup_dir = {});

    WebCommandProcessResult process(const contracts::WebCommand& command);

    // Read-only configuration preview.  It reuses merge/mask/validation/diff
    // logic but never writes disk, backs up, reloads, or mutates in-memory
    // processor state.
    WebCommandProcessResult preview_config(
        const contracts::WebJson& request_body);

    void set_persistence_paths(std::string config_path,
                               std::string backup_dir) {
        config_path_ = std::move(config_path);
        backup_dir_ = std::move(backup_dir);
    }

    void set_config_updated_callback(ConfigUpdatedCallback callback) {
        config_updated_ = std::move(callback);
    }

    // Hot-apply an externally committed config (e.g. backup import) so live
    // views and the WebUI read model refresh without a process restart.
    void notify_config_updated(
        const std::shared_ptr<const contracts::ConfigView>& updated);

    // Main-loop executor for domain write commands submitted by extension
    // routes (categories/tags/speed/...).  Set by the composition root.
    using DomainCommandHandler =
        std::function<WebCommandProcessResult(const contracts::WebCommand&)>;
    void set_domain_command_handler(DomainCommandHandler handler) {
        domain_handler_ = std::move(handler);
    }

    const contracts::NotifyConfigView& notify_config() const {
        return current_notify_;
    }
    const contracts::WebConfigView& web_config() const {
        return current_web_;
    }
    const std::shared_ptr<const contracts::ConfigView>& full_config() const {
        return current_full_config_;
    }

private:
    WebCommandProcessResult process_config_command(
        const contracts::WebCommand& command,
        const std::string& command_type);

    std::shared_ptr<const contracts::ConfigView> initial_config_;
    std::shared_ptr<const contracts::ConfigView> current_full_config_;
    notify::NotifyModule* notify_;
    webui::WebuiModule* web_;
    std::string config_path_;
    std::string backup_dir_;
    ConfigUpdatedCallback config_updated_;
    DomainCommandHandler domain_handler_;
    contracts::NotifyConfigView current_notify_;
    contracts::WebConfigView current_web_;
};

void drain_web_commands(webui::WebuiModule& web,
                         WebCommandProcessor& processor);

contracts::HttpResponse make_json_http_response(
    int status, contracts::WebJson body);

contracts::WebJson transfer_batch_json(
    const transfer::TransferBatchResult& batch);
contracts::WebJson transfer_progress_json(
    const transfer::TransferBatchResult& batch);
contracts::WebJson transfer_state_body(
    contracts::WebJson state,
    const transfer::TransferBatchResult& batch);
contracts::WebJson transfer_batches_body(
    const transfer::TransferBatchResult& batch);

contracts::WebJson traffic_history_json(
    const contracts::TrafficSnapshotView* snapshot);
contracts::HttpResponse traffic_history_response(
    std::function<std::optional<contracts::TrafficSnapshotView>()> read);

int run_app(int argc, char** argv);

std::shared_ptr<transfer::TransferDownloaderPort> make_qb_transfer_target_adapter(
    const contracts::TransferTargetView& target);

std::unique_ptr<speed_policy::SpeedCurveStateSlice> make_speed_curve_slice(
    state_ledger::StateLedger& ledger);

std::unique_ptr<fuse::FuseStateSlice> make_fuse_state_slice(
    state_ledger::StateLedger& ledger);

std::unique_ptr<transfer::TransferStateSlice> make_transfer_state_slice(
    state_ledger::StateLedger& ledger);

}  // namespace auto_qb::app