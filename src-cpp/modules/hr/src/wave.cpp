#include "auto_qb/hr/wave.hpp"

#include <algorithm>
#include <cmath>
#include <ctime>
#include <iomanip>
#include <set>
#include <sstream>

#include "auto_qb/hr/parse.hpp"

namespace auto_qb::hr {
namespace {

double iso_epoch(const std::string& iso) {
    int y = 0, mo = 0, d = 0, h = 0, mi = 0, s = 0;
    if (std::sscanf(iso.c_str(), "%4d-%2d-%2d %2d:%2d:%2d", &y, &mo, &d, &h, &mi, &s) != 6) return 0.0;
    // days_from_civil (Howard Hinnant), UTC；只用于行序比较。
    y -= mo <= 2;
    long long era = (y >= 0 ? y : y - 399) / 400;
    unsigned yoe = static_cast<unsigned>(y - era * 400);
    unsigned doy = (153u * static_cast<unsigned>(mo + (mo > 2 ? -3 : 9)) + 2u) / 5u + static_cast<unsigned>(d) - 1u;
    unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    long long days = era * 146097 + static_cast<long long>(doe) - 719468;
    return static_cast<double>(days * 86400 + h * 3600 + mi * 60 + s);
}

constexpr int kMissingGraceWaves = 2;
constexpr double kLaneRetentionMin = 0.7;

bool lane_covers_done(const HrLaneState& st, double done) {
    if (st.full_depth) return true;
    if (done <= 0.0 || st.cutoff_done <= 0.0) return false;
    return done >= st.cutoff_done;
}

double entry_done_epoch(const HrEntry& entry) {
    if (!entry.done_iso || entry.done_iso->empty()) return 0.0;
    return iso_epoch(*entry.done_iso);
}

std::string verified_source_for_lane(const std::string& lane) {
    if (lane == "B") return "satisfied";
    if (lane == "D") return "absent";
    return "not-listed";
}

void release_verified(HrSiteData& data, const HrEntry& entry, const std::string& source, double now) {
    for (const auto& h : {entry.infohash_v1, entry.infohash_v2}) {
        if (h.empty() || data.verified.contains(h)) continue;
        HrVerified record;
        record.infohash = h;
        record.tid = entry.tid;
        record.verified_ts = now;
        record.source = source;
        data.verified[h] = std::move(record);
    }
}

struct LaneRuntime {
    HrLaneState state;
    int page_no = 1;
    std::string direction;
    std::vector<std::optional<double>> prev_dones;
    int zero_remain_streak = 0;
    bool active = true;
    bool settled = false;
};

void settle_lane(HrLaneState& st, const std::string& failed_detail, const std::string& truncated_detail, bool count_failure) {
    if (st.pages == 0) {
        st.status = "failed";
        st.detail = failed_detail;
        if (count_failure) st.fail_streak += 1;
    } else {
        st.status = "ok";
        st.full_depth = false;
        st.detail = truncated_detail;
    }
}

std::vector<HrHistoryEvent> append_event(HrSiteData& data, const HrHistoryEvent& ev, double now) {
    auto history = data.history;
    history.push_back(ev);
    return prune_history(history, now);
}

bool position_covered(const HrEntry& entry, const std::map<std::string, LaneRuntime>& runtime) {
    const double done = entry_done_epoch(entry);
    if (done <= 0.0) return false;
    for (const auto& lane : kFetchLanes) {
        const auto it = runtime.find(lane);
        if (it == runtime.end() || !it->second.state.ok()) return false;
        if (!lane_covers_done(it->second.state, done)) return false;
    }
    return true;
}

}  // namespace

HrWaveRunner::HrWaveRunner(const HrAdapter& adapter, HrFetcherPort& fetcher, HrWaveConfig config, Clock clock)
    : adapter_(adapter), fetcher_(fetcher), config_(config), clock_(std::move(clock)) {}

HrWaveResult HrWaveRunner::run_wave(HrSiteData& data, const std::vector<std::string>& lanes, bool force) {
    const double start_ts = clock_ ? clock_() : static_cast<double>(std::time(nullptr));
    auto now_fn = [&]() { return clock_ ? clock_() : static_cast<double>(std::time(nullptr)); };

    HrWaveResult result;
    HrWaveMeta prev_meta = data.wave;
    std::map<std::string, LaneRuntime> runtime;
    std::vector<std::string> order;
    for (const auto& lane : lanes) {
        if (runtime.count(lane)) continue;
        order.push_back(lane);
        LaneRuntime rt;
        rt.state.lane = lane;
        rt.state.wave_ts = 0.0;
        rt.state.status = "idle";
        auto prev = prev_meta.lanes.find(lane);
        if (prev != prev_meta.lanes.end()) {
            rt.state.fail_streak = prev->second.fail_streak;
            rt.state.count_mismatch_streak = prev->second.count_mismatch_streak;
        }
        runtime[lane] = rt;
    }

    int pages_left = std::max(1, config_.max_pages_per_wave);
    std::map<std::string, int> counter_claims;
    std::set<std::string> counter_seen;
    std::map<int, HrEntry> seen_entries;  // 本波实际见到的行（按 tid），用于接管/退役/prev_a
    std::vector<std::string> notes;
    bool parse_problem = false;
    bool had_error = false;
    bool budget_limited = false;
    bool retry_aborted = false;
    int pages_fetched = 0;

    // 登录失效/停机让位：只有人工动作或进程停止才会改变局面 —— 不推档位失败计数、
    // 不覆盖既有波证据(与 Python HrLoginExpired/停机语义一致)。
    auto yield_result = [&](const std::string& action, const std::string& why) {
        HrWaveResult out;
        out.action = action;
        out.reason = why;
        out.alerted = action == "error";
        out.pages_fetched = pages_fetched;
        out.elapsed_s = std::max(0.0, now_fn() - start_ts);
        return out;
    };

    auto any_active = [&]() {
        for (const auto& [_, rt] : runtime) if (rt.active) return true;
        return false;
    };

    while (pages_left > 0 && any_active()) {
        bool progressed = false;
        for (const auto& lane : order) {
            if (pages_left <= 0) break;
            auto& rt = runtime[lane];
            if (!rt.active) continue;
            std::string url = adapter_.page_url(lane, rt.page_no);
            HrFetchResponse resp = fetcher_.fetch_text(url);
            if (!resp.ok) {
                if (resp.login_expired) {
                    return yield_result("error", resp.error.empty()
                                                     ? "命中登录页, 登录态失效, 需人工处理" : resp.error);
                }
                if (resp.stopped) {
                    // 停机/热更新打断在途任务：让位而非档位失败。
                    return yield_result("waiting", resp.error.empty() ? "取数已停止, 本轮让位" : resp.error);
                }
                if (resp.budget_limited) {
                    budget_limited = true;
                    retry_aborted = true;
                    notes.push_back(resp.error.empty() ? "本波请求预算受限, 全档让位" : resp.error);
                    for (const auto& l2 : order) {
                        auto& r2 = runtime[l2];
                        if (!r2.active) continue;
                        settle_lane(r2.state, "预算受限", "预算受限(截断)", false);
                        r2.active = false;
                        r2.settled = true;
                    }
                    break;
                }
                if (resp.retry_after > 0) {
                    const double now = now_fn();
                    data.retry_after_until = now + std::min(resp.retry_after, 86400.0);
                    budget_limited = true;
                    retry_aborted = true;
                    notes.push_back("站点要求等待 Retry-After, 全档让位");
                    for (const auto& l2 : order) {
                        auto& r2 = runtime[l2];
                        if (!r2.active) continue;
                        settle_lane(r2.state, "站点要求等待 Retry-After", "站点要求等待 Retry-After(截断)", false);
                        r2.active = false;
                        r2.settled = true;
                    }
                    break;
                }
                if (resp.channel_unavailable || resp.stopped) {
                    had_error = true;
                    std::string why = resp.error.empty() ? (resp.stopped ? "取数已停止" : "取数通道不可用") : resp.error;
                    notes.push_back("波级取数失败: " + why);
                    for (const auto& l2 : order) {
                        auto& r2 = runtime[l2];
                        if (!r2.active) continue;
                        settle_lane(r2.state, why, why + "(失效点之前数据有效)", true);
                        r2.active = false;
                        r2.settled = true;
                    }
                    break;
                }
                // 页面级失败：该档截断，其它档继续；不消耗 pages_left。
                had_error = true;
                std::string why = resp.error.empty() ? "页面取数失败" : resp.error;
                notes.push_back("档位 " + lane + " 页面取数失败: " + why);
                settle_lane(rt.state, "页面取数失败", "页面取数失败(失效点之前数据有效)", true);
                rt.active = false;
                rt.settled = true;
                continue;
            }
            --pages_left;
            ++pages_fetched;
            progressed = true;
            const std::string& html = resp.text;
            if (adapter_.looks_like_login(html)) {
                // 内容命中登录页与扩展声明 login-page 同口径：本轮让位，不推档位失败、不覆盖波证据。
                return yield_result("error", "命中登录页(档位 " + lane + " 第 " +
                                                 std::to_string(rt.page_no) + " 页): 登录态失效, 需人工处理");
            }
            if (adapter_.looks_like_challenge(html)) {
                had_error = true;
                notes.push_back("档位 " + lane + " 命中挑战页");
                settle_lane(rt.state, "命中挑战页", "命中挑战页(失效点之前数据有效)", true);
                rt.active = false;
                rt.settled = true;
                continue;
            }
            ParsedScope parsed = adapter_.parse_page(lane, html);
            if (rt.state.wave_ts <= 0.0) rt.state.wave_ts = now_fn();
            if (!parsed.header_found) {
                parse_problem = true;
                std::string why = "第 " + std::to_string(rt.page_no) + " 页未找到 HR 表(疑似改版)";
                notes.push_back("档位 " + lane + " " + why + ", 该档证据在此截断");
                settle_lane(rt.state, why, why, true);
                rt.active = false;
                rt.settled = true;
                continue;
            }
            if (parsed.missing_field_rate > 0.0) {
                parse_problem = true;
                std::ostringstream oss;
                oss << "第 " << rt.page_no << " 页必填字段缺失率 " << std::fixed << std::setprecision(0)
                    << parsed.missing_field_rate * 100.0 << "%";
                std::string why = oss.str();
                notes.push_back("档位 " + lane + " " + why + ", 该档证据在此截断");
                settle_lane(rt.state, why, why, true);
                rt.active = false;
                rt.settled = true;
                continue;
            }
            // 排序校验（基于原始行序的完成时间）
            std::vector<std::optional<double>> dones;
            for (const auto& e : parsed.entries) {
                if (e.done_iso) {
                    double ep = iso_epoch(*e.done_iso);
                    if (ep > 0) dones.push_back(ep);
                }
            }
            OrderViolation check = order_violations(dones);
            std::string page_bad;
            std::string direction = rt.direction;
            if (check.ok) {
                if (direction.empty()) {
                    rt.direction = check.direction;
                    direction = check.direction;
                } else if (check.direction != direction) {
                    page_bad = "方向翻转(本页 " + check.direction + ", 波级 " + direction + ")";
                }
            }
            if (page_bad.empty() && check.inversions > 0) {
                page_bad = "页内逆序 " + std::to_string(check.inversions) + " 处";
            }
            if (page_bad.empty() && cross_page_violation(rt.prev_dones, dones, direction)) {
                page_bad = "跨页乱序";
            }
            if (!page_bad.empty()) {
                parse_problem = true;
                std::string detail = "排序违反(" + page_bad + ")";
                rt.state.detail = detail;
                notes.push_back("档位 " + lane + " 第 " + std::to_string(rt.page_no) + " 页" + detail +
                                "(强制早停: 失效点之前数据有效, 该档等下周期)");
                settle_lane(rt.state, detail, detail, true);
                rt.state.detail = detail;
                rt.active = false;
                rt.settled = true;
                continue;
            }
            rt.prev_dones = dones;

            ++rt.state.pages;
            // 计数上交：首个非 None 胜出
            for (const auto& [cl, claimed] : adapter_.parse_counters(html)) {
                if (counter_seen.insert(cl).second) counter_claims[cl] = claimed;
            }
            // 行合并：保留 first_seen / infohash；更新 last_seen；重见清除观察计数
            const double now = now_fn();
            for (const auto& row : parsed.entries) {
                HrEntry entry = row;
                auto old = data.index.find(entry.tid);
                if (old != data.index.end()) {
                    entry.first_seen = old->second.first_seen > 0.0 ? old->second.first_seen : now;
                    if (entry.infohash_v1.empty()) entry.infohash_v1 = old->second.infohash_v1;
                    if (entry.infohash_v2.empty()) entry.infohash_v2 = old->second.infohash_v2;
                } else {
                    if (entry.first_seen <= 0.0) entry.first_seen = now;
                    const auto got = data.downloaded.find(entry.tid);
                    if (got != data.downloaded.end()) {
                        if (entry.infohash_v1.empty()) entry.infohash_v1 = got->second.infohash_v1;
                        if (entry.infohash_v2.empty()) entry.infohash_v2 = got->second.infohash_v2;
                    }
                }
                entry.last_seen = now;
                entry.active = true;
                entry.missing_streak = 0;
                const std::string identity = !entry.infohash_v1.empty() ? entry.infohash_v1 : entry.infohash_v2;
                if (!identity.empty()) {
                    // 命中即撤销既有放行；同一 infohash 挂在别的 tid 名下时新行接管、旧条目退役。
                    data.verified.erase(identity);
                    for (auto& [other_tid, other] : data.index) {
                        if (other_tid == entry.tid || !other.active) continue;
                        if (other.infohash_v1 == identity || other.infohash_v2 == identity) other.active = false;
                    }
                }
                seen_entries[entry.tid] = entry;
                data.index[entry.tid] = std::move(entry);
            }
            rt.state.rows += static_cast<int>(parsed.entries.size());

            // cutoff_done = 已见最深（最老）行的完成时刻
            double page_deepest = 0.0;
            for (const auto& e : parsed.entries) if (e.done_iso) {
                double ep = iso_epoch(*e.done_iso);
                if (ep > 0 && (page_deepest <= 0.0 || ep < page_deepest)) page_deepest = ep;
            }
            if (page_deepest > 0.0 && (rt.state.cutoff_done <= 0.0 || page_deepest < rt.state.cutoff_done)) {
                rt.state.cutoff_done = page_deepest;
            }

            // 停翻 2：页尾连续 remain == 0 达阈值 → 全深度
            int tail_zero = 0;
            for (auto it = parsed.entries.rbegin(); it != parsed.entries.rend(); ++it) {
                if (it->remain_seconds.has_value() && *it->remain_seconds == 0) ++tail_zero;
                else break;
            }
            int streak = rt.zero_remain_streak;
            if (!parsed.entries.empty() && tail_zero == static_cast<int>(parsed.entries.size())) {
                streak += tail_zero;
            } else if (tail_zero > 0) {
                streak = tail_zero;
            } else {
                streak = 0;
            }
            rt.zero_remain_streak = streak;
            if (streak >= kZeroRemainStreak) {
                rt.state.status = "ok";
                rt.state.full_depth = true;
                rt.state.detail = "到期段强信号(连续 " + std::to_string(streak) + " 行剩余考察时间为 0, 深处全是到期行)";
                rt.active = false;
                rt.settled = true;
                continue;
            }

            // 末页判定：无真实下一页链接且脚本标记也未显示还有下一页
            auto marks = page_javascript_marks(html);
            bool marks_says_next = marks.has_value() && marks->first > 0 && marks->second > 0 && marks->second < marks->first;
            if (!parsed.has_next && !marks_says_next) {
                rt.state.status = "ok";
                rt.state.full_depth = true;
                rt.state.detail = "已翻到末页";
                rt.active = false;
                rt.settled = true;
                continue;
            }
            ++rt.page_no;
        }
        if (!progressed) break;
    }

    // 剩余未完成档收尾
    for (const auto& lane : order) {
        auto& rt = runtime[lane];
        if (!rt.active) continue;
        HrLaneState& st = rt.state;
        if (st.pages > 0 && pages_left <= 0) {
            budget_limited = true;
            const std::string why = "达到单波页数上限(" + std::to_string(std::max(1, config_.max_pages_per_wave)) + ")";
            notes.push_back("档位 " + lane + " " + why + ", 该档证据在截断点截止");
            settle_lane(st, why, why, false);
        } else if (st.pages == 0) {
            st.status = "failed";
            st.detail = pages_left <= 0 ? "本波未轮到取数(预算被其它档耗尽)" : "本波未取数";
            notes.push_back("档位 " + lane + " " + st.detail);
            st.fail_streak += 1;
        }
        rt.active = false;
    }

    // ---- 波终态汇总 ----
    int total_rows = 0;
    bool any_ok = false;
    bool all_ok = !order.empty();
    bool all_covered = !order.empty();
    bool all_claims_zero = true;
    for (const auto& lane : order) {
        const auto& st = runtime[lane].state;
        total_rows += st.rows;
        if (st.ok()) any_ok = true;
        else all_ok = false;
        if (!(st.pages > 0 || st.full_depth)) all_covered = false;
        auto claim = counter_claims.find(lane);
        if (claim == counter_claims.end() || claim->second != 0) all_claims_zero = false;
    }
    const bool zero_rows = !order.empty() && total_rows == 0 && all_ok;
    if (total_rows > 0) data.empty_confirmed_at = 0.0;

    bool depth_broken = false;
    for (const auto& lane : order) {
        auto& st = runtime[lane].state;
        if (st.ok()) st.fail_streak = 0;
        auto claim = counter_claims.find(lane);
        if (claim != counter_claims.end()) {
            st.count_claim = claim->second;
            st.count_match = (st.rows == claim->second);
        } else {
            st.count_claim = std::nullopt;
            st.count_match = std::nullopt;
        }
        if (st.ok() && st.full_depth && st.count_match.has_value() && !*st.count_match) {
            st.count_mismatch_streak += 1;
            depth_broken = true;
        } else {
            st.count_mismatch_streak = 0;
        }
    }
    bool confirmed_empty = zero_rows && (data.empty_confirmed_at > 0.0 || all_claims_zero);
    bool releases_enabled = all_ok && all_covered && (!zero_rows || confirmed_empty) && !depth_broken;
    bool healthy = false;
    for (const auto& lane : order) {
        const auto& st = runtime[lane].state;
        if (st.ok() && (st.rows > 0 || st.full_depth)) healthy = true;
    }
    if (zero_rows && !confirmed_empty) notes.push_back("全档 0 行且未人工确认空集: 不签发放行");
    if (depth_broken) notes.push_back("全深度档位计数对不平: 冻结批量签发");

    const double now = now_fn();

    // ---- 未见条目退役状态机（对齐 Python _advance_observation/_freeze_terminal）----
    // 1) A 档观察期：未重见且各取数档覆盖了其完成时间位置 → missing_streak+1；达阈值退役并放行。
    int exits = 0;
    for (auto& [tid, entry] : data.index) {
        if (entry.lane != "A" || !entry.active || seen_entries.contains(tid)) continue;
        if (!position_covered(entry, runtime)) continue;  // 位置未被覆盖：streak 冻结（维持管束）
        entry.missing_streak += 1;
        if (entry.missing_streak >= kMissingGraceWaves) {
            entry.active = false;
            entry.missing_streak = 0;
            release_verified(data, entry, "not-listed", now);
            ++exits;
            notes.push_back("tid=" + std::to_string(tid) + " 失踪观察期出口: 连续 " +
                            std::to_string(kMissingGraceWaves) + " 波未重见且位置被覆盖, 判移出放行");
        }
    }
    // 2) 终态档冻结：B/C/D 条目本波未再见、且所属档覆盖了其完成时间位置 → 退役并落放行记录。
    int frozen = 0;
    for (auto& [tid, entry] : data.index) {
        if (seen_entries.contains(tid) || !entry.active || !lane_is_terminal(entry.lane)) continue;
        const auto rt_it = runtime.find(entry.lane);
        if (rt_it == runtime.end() || !rt_it->second.state.ok()) continue;
        if (!lane_covers_done(rt_it->second.state, entry_done_epoch(entry))) continue;
        entry.active = false;
        release_verified(data, entry, verified_source_for_lane(entry.lane), now);
        ++frozen;
    }
    if (frozen > 0) notes.push_back("终态冻结 " + std::to_string(frozen) + " 条");

    // 3) A 档流转守恒：上波 A 档 tid 在本波已见行中的留存率。
    double retention_ratio = -1.0;
    bool retention_ok = true;
    if (!prev_meta.prev_a_tids.empty()) {
        int retained = 0;
        for (const auto& [tid, _h] : prev_meta.prev_a_tids) {
            if (seen_entries.contains(tid)) ++retained;
        }
        retention_ratio = static_cast<double>(retained) / static_cast<double>(prev_meta.prev_a_tids.size());
        retention_ok = retention_ratio >= kLaneRetentionMin;
        if (!retention_ok) notes.push_back("A 档流转守恒不达标(留存率 " +
                                           std::to_string(static_cast<int>(retention_ratio * 100.0)) + "%), 批量未列出签发冻结");
    }

    HrWaveMeta meta;
    meta.wave_ts = now;
    meta.healthy_ts = healthy ? now : prev_meta.healthy_ts;
    meta.idle_mode = prev_meta.idle_mode;
    for (const auto& lane : order) meta.lanes[lane] = runtime[lane].state;
    meta.releases_enabled = releases_enabled;
    meta.zero_rows = zero_rows;
    meta.retention_ratio = retention_ratio;
    meta.retention_ok = retention_ok;
    for (const auto& [tid, entry] : seen_entries) {
        if (entry.lane == "A") {
            meta.prev_a_tids[tid] = !entry.infohash_v1.empty() ? entry.infohash_v1 : entry.infohash_v2;
        }
    }
    std::ostringstream note_stream;
    for (std::size_t i = 0; i < notes.size(); ++i) {
        if (i) note_stream << "; ";
        note_stream << notes[i];
    }
    meta.notes = note_stream.str();
    data.wave = meta;
    data.fetched_at = now;

    result.pages_fetched = pages_fetched;
    result.entries = static_cast<int>(data.index.size());
    result.verified_count = static_cast<int>(data.verified.size());
    result.releases_signed = exits;
    result.parse_problem = parse_problem;
    result.had_error = had_error;
    result.wave = meta;

    bool all_failed = !order.empty();
    for (const auto& lane : order) if (runtime[lane].state.ok()) all_failed = false;
    if (retry_aborted) {
        result.action = "waiting";
    } else if (all_failed) {
        result.action = "error";
    } else if (parse_problem || had_error || budget_limited) {
        result.action = "partial";
    } else {
        result.action = "refreshed";
    }
    if (result.action == "refreshed" && budget_limited) result.action = "partial";
    if (result.action == "partial" && parse_problem && !had_error && !budget_limited) result.reason_kind = "parse";
    else if (result.action == "partial" && budget_limited) result.reason_kind = "budget";
    else if (result.action == "partial" && had_error) result.reason_kind = "parse";
    else result.reason_kind.clear();
    result.reason = meta.notes;
    if (result.reason.size() > 200) result.reason.resize(200);
    for (const auto& lane : order) {
        const auto& st = runtime[lane].state;
        std::string tag = st.ok() ? "[x]" : (st.status == "failed" ? "x" : "-");
        std::string text = lane + ":" + tag + " " + std::to_string(st.rows) + "行/" + std::to_string(st.pages) + "页";
        if (st.full_depth) text += "(全深度)";
        if (st.count_claim) text += "/声明" + std::to_string(*st.count_claim) +
            ((st.count_match && !*st.count_match) ? " 对不平" : "");
        result.lane_texts.push_back(text);
    }
    result.alerted = false;
    for (const auto& lane : order) {
        const auto& st = runtime[lane].state;
        if (st.fail_streak >= 3 || st.count_mismatch_streak >= 3) result.alerted = true;
    }
    result.elapsed_s = std::max(0.0, now - start_ts);

    if (any_ok) {
        data.expires_at = now + std::min(config_.reuse_window, config_.refresh_interval);
    } else {
        data.expires_at = 0.0;
    }

    HrHistoryEvent ev;
    ev.ts = now;
    ev.kind = "wave";
    ev.trigger = force ? "manual" : "auto";
    ev.action = result.action;
    ev.reason = result.reason;
    ev.reason_kind = result.reason_kind;
    ev.pages = pages_fetched;
    ev.rows = total_rows;
    ev.verified = result.releases_signed;
    ev.elapsed_s = result.elapsed_s;
    for (const auto& lane : order) ev.lanes.push_back(runtime[lane].state.to_json());
    for (std::size_t i = 0; i < notes.size() && i < 5; ++i) ev.notes.push_back(notes[i]);
    ev.by = data.writer_instance.size() > 6 ? data.writer_instance.substr(0, 6) : data.writer_instance;
    data.history = append_event(data, ev, now);

    return result;
}

}  // namespace auto_qb::hr