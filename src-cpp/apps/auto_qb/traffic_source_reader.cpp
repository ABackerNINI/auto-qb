#include "traffic_source_reader.hpp"

#include <algorithm>
#include <filesystem>
#include <stdexcept>

#include "auto_qb/platform/fs.hpp"

namespace auto_qb::app {

const char* CODE_DAT_MISSING = "dat_missing";
const char* CODE_DAT_EMPTY = "dat_empty";
const char* CODE_SOURCE_MISSING = "source_missing";

namespace {

std::string to_lower(const std::string& s) {
    std::string out = s;
    std::transform(out.begin(), out.end(), out.begin(), [](unsigned char c) { return std::tolower(c); });
    return out;
}

bool starts_with_lstrip(const std::string& text, const std::string& prefix) {
    size_t i = 0;
    if (text.size() >= 3 && static_cast<unsigned char>(text[0]) == 0xEF &&
        static_cast<unsigned char>(text[1]) == 0xBB && static_cast<unsigned char>(text[2]) == 0xBF) {
        i = 3;
    }
    while (i < text.size() && (text[i] == ' ' || text[i] == '\t' || text[i] == '\r' || text[i] == '\n')) ++i;
    return text.compare(i, prefix.size(), prefix) == 0;
}

}  // namespace

SourceSeriesResult read_source_series(const std::string& dat_path) {
    SourceSeriesResult result;
    std::string text;
    try {
        text = platform::read_text_file(std::filesystem::path(dat_path));
    } catch (const std::exception& e) {
        result.fail = ReadFail{CODE_DAT_MISSING, "流量数据读取失败: " + std::string(e.what()),
                               "读取流量数据失败(" + dat_path + "): " + e.what()};
        return result;
    }

    const std::string lower = to_lower(dat_path);
    const bool ends_tsv = lower.size() >= 4 && lower.compare(lower.size() - 4, 4, ".tsv") == 0;
    const bool is_tsv = ends_tsv || starts_with_lstrip(text, "# schema=");

    if (is_tsv) {
        auto parsed = parse_history_tsv(text);
        result.rows = std::move(parsed.rows);
        result.bad = parsed.bad;
        if (!parsed.meta.error.empty()) {
            result.fail = ReadFail{CODE_DAT_EMPTY, "流量数据源格式不可用: " + parsed.meta.error,
                                   "流量数据源格式不可用(" + dat_path + "): " + parsed.meta.error};
            return result;
        }
    } else {
        auto legacy = parse_history_dat(text);
        result.rows = legacy_rows_to_day_rows(legacy.rows);
        result.bad = legacy.bad;
    }

    if (result.rows.empty()) {
        result.fail = ReadFail{CODE_DAT_EMPTY, "流量数据无有效记录",
                               "流量数据无有效记录(" + dat_path + ")"};
    }
    return result;
}

}  // namespace auto_qb::app
