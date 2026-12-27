// GTM 日序列导入合并规则(纯逻辑): 仅补本工具没有的日期, 已有日期不动;
// 历史日总量按原值、公网按总量、内网 '-'、标记 imported; 当日差值按缺口补记进公网且每自然日一次。
#pragma once

#include <cstdint>
#include <string>
#include <vector>

#include "gtm/day_series.hpp"
#include "gtm/state.hpp"

namespace gtm {

struct ImportRow {
    std::string date;  // YYYY-MM-DD
    std::uint64_t up_bytes = 0;
    std::uint64_t down_bytes = 0;
};

struct ImportResult {
    bool ok = false;
    std::size_t added_days = 0;
    std::size_t skipped_existing_days = 0;
    std::size_t rejected_rows = 0;
    std::uint64_t today_topup_up = 0;
    std::uint64_t today_topup_down = 0;
    bool today_topup_applied = false;
    std::vector<std::string> errors;
    std::vector<std::string> warnings;
};

// 合并导入行到 day_series, 并更新 state 的当日公网补记与幂等标记。
// today = 本地当日 YYYY-MM-DD(由调用方按当前时钟给出, 便于注入单测)。
[[nodiscard]] ImportResult merge_import(DaySeries& series, State& state,
                                        const std::vector<ImportRow>& rows, std::string_view today);

}  // namespace gtm
