#pragma once

#include <optional>
#include <string>
#include <vector>

#include "traffic_history_curves.hpp"

namespace auto_qb::app {

// 读不到文件 / 解析不出行时的原因码(快照 reasons.code 契约面)。
extern const char* CODE_DAT_MISSING;
extern const char* CODE_DAT_EMPTY;
//: 空路径在调用方特判(不读盘); 常量放这里是 reasons.code 取值契约单点。
extern const char* CODE_SOURCE_MISSING;

struct ReadFail {
    std::string code;
    std::string text;
    std::string log;
};

struct SourceSeriesResult {
    std::vector<DayRow> rows;
    int bad = 0;
    std::optional<ReadFail> fail;
};

// 读流量数据源(dat 或 gtm-c++ tsv) -> 按日 DayRow 列表 + 坏行数 + 失败(不抛异常)。
// 格式由扩展名/首行模式判定; 读不到文件 OSError -> dat_missing; 有文件但无有效记录 -> dat_empty。
SourceSeriesResult read_source_series(const std::string& dat_path);

}  // namespace auto_qb::app
