#include "auto_qb/hr/resolve.hpp"

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <utility>

namespace auto_qb::hr {

namespace {

int identity_rank(HrIdentity identity) {
    switch (identity) {
        case HrIdentity::Hr:
            return 3;
        case HrIdentity::Released:
            return 2;
        case HrIdentity::NoEvidence:
            return 1;
    }
    return 0;
}

// 放行依据强度(对齐 _RELEASE_SRC_STRENGTH): D 免罪 > B 达标 > 缺席式放行。
int released_strength(const std::string& src) {
    if (src == kSourceExempt) return 3;
    if (src == kSourceSatisfied) return 2;
    return 1;
}

// 双 hash 平局合并: 后到行是否替换已保留行(纯展示口径, 无判定翻转)。
bool tie_prefer(const HrResolution& res, const HrEntry* entry,
                const HrResolution& best, const HrEntry* best_entry) {
    if (res.identity == HrIdentity::Hr && best.identity == HrIdentity::Hr) {
        const std::optional<long long> remain =
            entry ? entry->remain_seconds : std::nullopt;
        const std::optional<long long> best_remain =
            best_entry ? best_entry->remain_seconds : std::nullopt;
        return remain.has_value() && (!best_remain.has_value() || *remain < *best_remain);
    }
    if (res.identity == HrIdentity::Released && best.identity == HrIdentity::Released) {
        const bool res_c = entry != nullptr && entry->lane == kLaneUnsatisfied;
        const bool best_c = best_entry != nullptr && best_entry->lane == kLaneUnsatisfied;
        if (res_c || best_c) {
            return res_c && !best_c;
        }
        return released_strength(res.released_src) > released_strength(best.released_src);
    }
    return false;
}

}  // namespace

const char* hr_identity_value(HrIdentity identity) {
    switch (identity) {
        case HrIdentity::Hr:
            return "hr";
        case HrIdentity::Released:
            return "released_non_hr";
        case HrIdentity::NoEvidence:
            return "no_evidence";
    }
    return "no_evidence";
}

bool HrVerified::has_anchor_snapshot() const {
    return anchor_added_on != 0 || anchor_downloaded != 0 || anchor_completion_on >= 0 ||
           anchor_progress > 0.0;
}

std::string HrAnchor::drift_reason(const HrVerified& ver) const {
    if (!ver.has_anchor_snapshot()) return "";
    if (ver.anchor_added_on != 0 && added_on != ver.anchor_added_on) {
        return "added_on 变化(删种重加 / 重新添加)";
    }
    if (downloaded < ver.anchor_downloaded) return "downloaded 变小(文件被删重下)";
    if (downloaded > ver.anchor_downloaded) return "downloaded 增长(本实例二次下载)";
    if (ver.anchor_completion_on >= 0 && completion_on != ver.anchor_completion_on) {
        return "completion_on 变化";
    }
    if (ver.anchor_progress > 0.0 && progress + 1e-9 < ver.anchor_progress) {
        return "progress 退回(重新下载)";
    }
    return "";
}

HrSiteFacts HrSiteFacts::of(const HrEntry& entry) {
    HrSiteFacts facts;
    facts.lane = entry.lane;
    facts.need_seed_seconds = entry.need_seed_seconds;
    facts.remain_seconds = entry.remain_seconds;
    facts.ratio = entry.ratio;
    facts.downloaded_bytes = entry.downloaded_bytes;
    return facts;
}

std::string HrJudgement::state_text() const {
    if (identity == HrIdentity::Hr) return "受管束";
    if (identity == HrIdentity::Released) return "已核实·放行";
    return "无站点证据(本地兜底)";
}

HrResolution resolve_identity(const HrSiteView& view, const std::string& infohash,
                             const std::optional<HrAnchor>& anchor) {
    if (const auto it = view.lane_a.find(infohash); it != view.lane_a.end()) {
        const HrEntry& entry = it->second;
        std::string remain;
        if (entry.remain_seconds.has_value()) {
            remain = ", 还差 " + std::to_string(*entry.remain_seconds / 3600) + "h";
        }
        return {HrIdentity::Hr, "清单命中·考察中(档位 A" + remain + ")", ""};
    }

    if (const auto it = view.lane_terminal.find(infohash); it != view.lane_terminal.end()) {
        const HrEntry& entry = it->second;
        if (entry.lane == kLaneSatisfied) {
            return {HrIdentity::Released, "清单命中·已达标(B, 终态放行)", kSourceSatisfied};
        }
        if (entry.lane == kLaneUnsatisfied) {
            return {HrIdentity::Released, "清单命中·未达标(C, 考核结论已定, 终态放行)", ""};
        }
        return {HrIdentity::Released, "清单命中·已免罪(D, 终态放行)", kSourceExempt};
    }

    if (const auto it = view.verified.find(infohash); it != view.verified.end()) {
        const HrVerified& ver = it->second;
        if (anchor.has_value()) {
            const std::string drift = anchor->drift_reason(ver);
            if (!drift.empty()) {
                return {HrIdentity::NoEvidence,
                        "锚点漂移(本机重下, 放行作废): " + drift, ""};
            }
        }
        std::string src_label = "覆盖范围内未列出";
        if (ver.source == kSourceExempt) src_label = "D 档已免罪";
        else if (ver.source == kSourceSatisfied) src_label = "已达标移出";
        char buf[32];
        std::snprintf(buf, sizeof(buf), "%.0f", ver.verified_ts);
        return {HrIdentity::Released,
                "放行记录(" + src_label + ", 依据 " + std::string(buf) + ")", ver.source};
    }

    return {HrIdentity::NoEvidence,
            view.notes.empty() ? "无有效站点证据(本地判据兜底)" : view.notes, ""};
}

std::optional<HrJudgement> judge_record(const HrSiteView* view,
                                        const std::vector<std::string>& infohashes,
                                        const std::optional<HrAnchor>& anchor) {
    if (view == nullptr || view->listing == "none") return std::nullopt;

    std::vector<std::string> keys;
    for (const auto& h : infohashes) {
        if (!h.empty()) keys.push_back(h);
    }
    if (keys.empty()) {
        HrJudgement out;
        out.identity = HrIdentity::NoEvidence;
        out.reason = "身份缺位(infohash 未回填)";
        out.site = view->site;
        return out;
    }

    std::optional<HrResolution> best;
    const HrEntry* best_entry = nullptr;
    for (const auto& h : keys) {
        const HrResolution res = resolve_identity(*view, h, anchor);
        const HrEntry* entry = nullptr;
        if (const auto it = view->lane_a.find(h); it != view->lane_a.end()) {
            entry = &it->second;
        } else if (const auto it = view->lane_terminal.find(h); it != view->lane_terminal.end()) {
            entry = &it->second;
        }
        if (!best.has_value()) {
            best = res;
            best_entry = entry;
            continue;
        }
        const int rk = identity_rank(res.identity);
        const int rk_best = identity_rank(best->identity);
        if (rk > rk_best || (rk == rk_best && tie_prefer(res, entry, *best, best_entry))) {
            best = res;
            best_entry = entry;
        }
    }

    HrJudgement out;
    out.identity = best->identity;
    out.reason = best->reason;
    out.released_src = best->released_src;
    out.site = view->site;
    if (best_entry != nullptr) {
        out.site_satisfied = best_entry->satisfied_verdict();
        out.facts = HrSiteFacts::of(*best_entry);
    }
    return out;
}

HrSafetyDisplay safety_display(const HrJudgement* judged, bool triggered, bool satisfied) {
    if (judged == nullptr || judged->identity == HrIdentity::NoEvidence) {
        if (satisfied) return {"safe", "local", "本地·达标"};
        if (triggered) return {"danger", "local", "本地·未达标"};
        return {"warning", "local", "本地·未达标(疑似辅种)"};
    }
    if (judged->identity == HrIdentity::Released) {
        if (judged->facts.has_value()) {
            const std::string& lane = judged->facts->lane;
            if (lane == kLaneSatisfied) return {"safe", "site_satisfied", "在线·已达标"};
            if (lane == kLaneUnsatisfied) return {"failed", "site_unsatisfied", "在线·未达标(终态)"};
            if (lane == kLaneExempt) return {"safe", "site_exempt", "在线·已免罪"};
        }
        if (judged->released_src == kSourceExempt) return {"safe", "site_exempt", "在线·已免罪"};
        if (judged->released_src == kSourceSatisfied) return {"safe", "site_satisfied", "在线·已达标"};
        return {"safe", "site_released", "在线·已核实，安全放行"};
    }
    return {"danger", "site_scope", "在线·考察中"};
}

HrSiteView build_site_view(const std::string& site, const std::string& listing,
                           const HrSiteData& data, const std::string& channel_state,
                           double generated_at) {
    HrSiteView view;
    view.site = site;
    view.listing = listing;
    view.revision = data.revision;
    view.channel_state = channel_state;
    view.generated_at = generated_at;
    view.healthy_ts = data.wave.healthy_ts;
    view.notes = data.wave.notes;
    for (const auto& [_, entry] : data.index) {
        if (!entry.active) continue;
        std::map<std::string, HrEntry>* target = nullptr;
        if (entry.lane == kLaneScope) {
            target = &view.lane_a;
        } else if (entry.lane == kLaneSatisfied || entry.lane == kLaneUnsatisfied ||
                   entry.lane == kLaneExempt) {
            target = &view.lane_terminal;
        }
        if (target == nullptr) continue;
        for (const auto& h : {entry.infohash_v1, entry.infohash_v2}) {
            if (!h.empty()) target->emplace(h, entry);
        }
    }
    view.verified = data.verified;
    return view;
}

}  // namespace auto_qb::hr
