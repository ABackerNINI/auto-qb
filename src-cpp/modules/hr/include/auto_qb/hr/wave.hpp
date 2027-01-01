#pragma once

#include <functional>
#include <map>
#include <string>
#include <vector>

#include "auto_qb/hr/adapters.hpp"
#include "auto_qb/hr/model.hpp"

namespace auto_qb::hr {

constexpr int kZeroRemainStreak = 5;

struct HrFetchResponse {
    bool ok = false;
    int status = 0;
    std::string text;
    std::string error;
    double retry_after = 0.0;
    bool channel_unavailable = false;
    bool stopped = false;
    bool budget_limited = false;  // 波内预算(间隔/日额/Retry-After/时间窗)截断
    bool login_expired = false;   // 扩展取到登录页：本轮让位，不推进档位失败计数
};

class HrFetcherPort {
public:
    virtual ~HrFetcherPort() = default;
    virtual HrFetchResponse fetch_text(const std::string& url) = 0;
};

struct HrWaveConfig {
    int max_pages_per_wave = 30;
    int max_requests_per_day = 240;
    double reuse_window = 7200.0;
    double refresh_interval = 43200.0;
};

struct HrWaveResult {
    std::string action;
    std::string reason;
    std::string reason_kind;  // "" / "budget" / "parse"
    int pages_fetched = 0;
    int entries = 0;
    int verified_count = 0;
    int releases_signed = 0;
    int torrents_fetched = 0;
    int torrents_failed = 0;
    double elapsed_s = 0.0;
    bool alerted = false;
    bool parse_problem = false;
    bool had_error = false;
    std::vector<std::string> lane_texts;
    HrWaveMeta wave;
};

// 单线程波次状态机：按 A/B/C 轮转翻页，遵守 max_pages_per_wave；不直接写盘。
class HrWaveRunner {
public:
    using Clock = std::function<double()>;

    HrWaveRunner(const HrAdapter& adapter, HrFetcherPort& fetcher, HrWaveConfig config, Clock clock = {});

    HrWaveResult run_wave(HrSiteData& data, const std::vector<std::string>& lanes = {"A", "B", "C"},
                          bool force = false);

private:
    const HrAdapter& adapter_;
    HrFetcherPort& fetcher_;
    HrWaveConfig config_;
    Clock clock_;
};

}  // namespace auto_qb::hr