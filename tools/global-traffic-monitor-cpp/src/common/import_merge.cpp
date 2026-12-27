#include "gtm/import_merge.hpp"

#include <algorithm>
#include <limits>
#include <unordered_set>

#include "gtm/file_io.hpp"

namespace gtm {
namespace {

std::uint64_t diff_non_negative(const std::uint64_t a, const std::uint64_t b) noexcept {
    return a > b ? a - b : 0;
}

std::uint64_t add_sat(const std::uint64_t a, const std::uint64_t b) noexcept {
    return a > std::numeric_limits<std::uint64_t>::max() - b ? std::numeric_limits<std::uint64_t>::max() : a + b;
}

}  // namespace

ImportResult merge_import(DaySeries& series, State& state,
                          const std::vector<ImportRow>& rows, const std::string_view today) {
    ImportResult result;
    const bool today_valid = parse_date_ordinal(today).has_value();
    if (!today_valid) {
        result.errors.push_back("当日日期非法: " + std::string(today));
        return result;
    }
    std::unordered_set<std::string> seen_dates;
    std::vector<ImportRow> filtered;
    for (const auto& row : rows) {
        if (!parse_date_ordinal(row.date).has_value()) {
            ++result.rejected_rows;
            result.warnings.push_back("跳过非法日期行: " + row.date);
            continue;
        }
        if (!seen_dates.insert(row.date).second) {
            ++result.rejected_rows;
            result.warnings.push_back("跳过重复日期行: " + row.date);
            continue;
        }
        filtered.push_back(row);
    }

    // 已有日期不动, 只补没有的日期(历史日)。
    for (const auto& row : filtered) {
        if (row.date == today) {
            continue;  // 当日按专门的补记规则处理
        }
        if (series.find(row.date) != nullptr) {
            ++result.skipped_existing_days;
            continue;
        }
        DayRow added;
        added.date = row.date;
        added.total_up = row.up_bytes;
        added.total_down = row.down_bytes;
        added.wan_up = row.up_bytes;
        added.wan_down = row.down_bytes;
        added.lan_up = std::nullopt;
        added.lan_down = std::nullopt;
        added.imported = true;
        series.upsert(std::move(added));
        ++result.added_days;
    }

    // 导入当日: GTM 当日值与本工具当日总量之差(不小于 0)一次性补记进公网, 每自然日只补记一次。
    const bool already_topped_up = state.import_day_topup[std::string(today)] == true;
    const auto today_it = std::find_if(filtered.begin(), filtered.end(),
                                       [&](const ImportRow& row) { return row.date == today; });
    if (today_it != filtered.end()) {
        const std::uint64_t gtm_total_up = today_it->up_bytes;
        const std::uint64_t gtm_total_down = today_it->down_bytes;
        const std::uint64_t tool_total_up = state.day == today ? state.day_up : 0;
        const std::uint64_t tool_total_down = state.day == today ? state.day_down : 0;
        const std::uint64_t topup_up = diff_non_negative(gtm_total_up, tool_total_up);
        const std::uint64_t topup_down = diff_non_negative(gtm_total_down, tool_total_down);
        if (!already_topped_up) {
            const bool same_day = (state.day == today);
            std::uint64_t wan_up = topup_up;
            std::uint64_t wan_down = topup_down;
            std::optional<std::uint64_t> lan_up = std::nullopt;
            std::optional<std::uint64_t> lan_down = std::nullopt;
            if (same_day) {
                state.day_wan_up = add_sat(state.day_wan_up.value_or(0), topup_up);
                state.day_wan_down = add_sat(state.day_wan_down.value_or(0), topup_down);
                wan_up = state.day_wan_up.value_or(0);
                wan_down = state.day_wan_down.value_or(0);
                lan_up = state.day_lan_up;
                lan_down = state.day_lan_down;
                if (topup_up > 0 || topup_down > 0) {
                    state.day_gap_count += 1;
                }
                state.wan_available = true;
                state.wan_unavailable_reason.clear();
            }
            DayRow* row = series.find(today);
            if (row == nullptr) {
                DayRow created;
                created.date = std::string(today);
                created.total_up = same_day ? state.day_up : 0;
                created.total_down = same_day ? state.day_down : 0;
                created.wan_up = wan_up;
                created.wan_down = wan_down;
                created.lan_up = lan_up;
                created.lan_down = lan_down;
                created.imported = true;
                series.upsert(std::move(created));
                ++result.added_days;
            } else {
                row->imported = true;
                row->total_up = same_day ? state.day_up : row->total_up.value_or(0);
                row->total_down = same_day ? state.day_down : row->total_down.value_or(0);
                row->wan_up = wan_up;
                row->wan_down = wan_down;
                if (same_day) {
                    row->lan_up = lan_up;
                    row->lan_down = lan_down;
                }
                row->wan_unavailable = false;
            }
            state.import_day_topup[std::string(today)] = true;
            result.today_topup_up = topup_up;
            result.today_topup_down = topup_down;
            result.today_topup_applied = true;
            result.warnings.push_back("导入当日补记公网 | up=" + std::to_string(topup_up) +
                                      " down=" + std::to_string(topup_down));
        } else {
            result.warnings.push_back("当日导入补记已做过, 跳过重复累加");
        }
    }
    result.ok = result.errors.empty();
    return result;
}

}  // namespace gtm
