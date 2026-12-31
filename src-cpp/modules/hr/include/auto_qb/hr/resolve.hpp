#pragma once

#include <map>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/hr/model.hpp"

namespace auto_qb::hr {

// 对齐 Python hr/resolve.py: v3 四行判定表 + 双 hash 保守合并 + 删除安全档位。
// 本模块是纯函数 + 不可变视图: 判定结果不可变, 读取线程零等待并发只读安全。

// 放行来源(对齐 model.py SOURCE_* 常量)。
inline constexpr const char* kSourceExempt = "absent";       // D 档(已免罪)
inline constexpr const char* kSourceNotListed = "not-listed";  // 覆盖范围内未列出
inline constexpr const char* kSourceSatisfied = "satisfied";  // B 档毕业后移出清单

// 档位字符串(对齐 model.py LANE_*)。
inline constexpr const char* kLaneScope = "A";
inline constexpr const char* kLaneSatisfied = "B";
inline constexpr const char* kLaneUnsatisfied = "C";
inline constexpr const char* kLaneExempt = "D";

// 种子 HR 身份(对齐 HrIdentity)。
enum class HrIdentity {
    Hr,            // 受管束(行 1: 命中考察中 A)
    Released,      // 放行(行 2: 终态档命中 / 行 3: 覆盖范围内未列出)
    NoEvidence,    // 行 4: 无有效站点证据 ⇒ 调用方本地判据兜底
};

// 身份序列化值(对齐 HrIdentity.value)。
const char* hr_identity_value(HrIdentity identity);

// 本实例下载锚点(对齐 HrAnchor): 辅助信号, 不是放行充分条件。
struct HrAnchor {
    long long added_on = 0;
    long long downloaded = 0;
    long long completion_on = -1;
    double progress = 0.0;
    long long seeding_time = 0;
    std::string name;
    bool excluded = false;

    // 与放行记录锚点比对, 漂移返回人话原因, 未漂移返回空串(对齐 drift_reason)。
    std::string drift_reason(const HrVerified& ver) const;
};

// 单个 infohash 的判定结果(内部; judge_record 对双 hash 取保守合并)。
struct HrResolution {
    HrIdentity identity = HrIdentity::NoEvidence;
    std::string reason;
    std::string released_src;
};

// 命中那一行的站点侧展示值(对齐 HrSiteFacts)。
struct HrSiteFacts {
    std::string lane;
    std::optional<long long> need_seed_seconds;
    std::optional<long long> remain_seconds;
    std::optional<double> ratio;
    std::optional<long long> downloaded_bytes;

    static HrSiteFacts of(const HrEntry& entry);
};

// 四个消费点最终要的语义(对齐 HrJudgement)。
struct HrJudgement {
    HrIdentity identity = HrIdentity::NoEvidence;
    std::string reason;
    std::optional<bool> site_satisfied;  // 站点明确结论; nullopt = 站点没给 ⇒ 本地兜底
    std::string site;
    std::optional<HrSiteFacts> facts;
    std::string released_src;

    bool is_hr() const { return identity == HrIdentity::Hr; }
    // 对齐 HrJudgement.state_text。
    std::string state_text() const;
};

// 一个站点的不可变判定视图(对齐 HrSiteView)。
struct HrSiteView {
    std::string site;
    std::string listing = "list";  // "list" 清单型 | "none" 全站型(不取数, 恒行 4)
    long long revision = 0;
    std::string channel_state = "disabled";
    double generated_at = 0.0;
    double healthy_ts = 0.0;
    std::map<std::string, HrEntry> lane_a;
    std::map<std::string, HrEntry> lane_terminal;
    std::map<std::string, HrVerified> verified;
    std::string notes;

    bool has_evidence() const { return !lane_a.empty() || !lane_terminal.empty() || !verified.empty(); }
};

// 一个 infohash 走四行判定表(对齐 resolve_identity, 按序先命中先出)。
HrResolution resolve_identity(const HrSiteView& view, const std::string& infohash,
                             const std::optional<HrAnchor>& anchor);

// 收口判定(对齐 judge_record)。view 为空 / listing=none 返回 nullopt(本模块不适用)。
// infohashes 传 (v1, v2); 取两者中更保守的结论(管束 > 放行 > 无证据)。
std::optional<HrJudgement> judge_record(const HrSiteView* view,
                                        const std::vector<std::string>& infohashes,
                                        const std::optional<HrAnchor>& anchor);

// 删除安全档位三元组(对齐 HrSafetyDisplay)。
struct HrSafetyDisplay {
    std::string safety;
    std::string src;
    std::string text;
};

// 由判定结果派生删除安全档位 × 来源档位(对齐 safety_display, 不新造判定)。
HrSafetyDisplay safety_display(const HrJudgement* judged, bool triggered, bool satisfied);

// 由站点数据构造不可变视图(对齐 build_site_view)。
HrSiteView build_site_view(const std::string& site, const std::string& listing,
                           const HrSiteData& data, const std::string& channel_state,
                           double generated_at);

}  // namespace auto_qb::hr
