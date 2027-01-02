#include "test_framework.hpp"

#include <cstdint>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "auto_qb/contracts/web_ports.hpp"
#include "traffic_history_curves.hpp"
#include "traffic_source_reader.hpp"

namespace {
using Json = auto_qb::contracts::WebJson;
namespace app = auto_qb::app;
namespace fs = std::filesystem;

constexpr const char* kTsvHeader =
    "date\ttotal_up\ttotal_down\twan_up\twan_down\tlan_up\tlan_down\tgap_count\tgap_seconds\tflags";

std::string tsv_row(const std::string& date, const std::string& total_up, const std::string& total_down,
                    const std::string& wan_up, const std::string& wan_down, const std::string& lan_up,
                    const std::string& lan_down, const std::string& gap_count, const std::string& gap_seconds,
                    const std::string& flags) {
    return date + "\t" + total_up + "\t" + total_down + "\t" + wan_up + "\t" + wan_down + "\t" + lan_up +
           "\t" + lan_down + "\t" + gap_count + "\t" + gap_seconds + "\t" + flags;
}

bool throws_invalid_period(const std::string& period) {
    try {
        app::aggregate_series({}, period, "total", "2026-09-04", "wan");
        return false;
    } catch (const std::invalid_argument&) {
        return true;
    } catch (...) {
        return false;
    }
}

void test_parse_dat() {
    const std::string text =
        "lines: 2\n"
        "2026/09/04 100/200\n"
        "2026/09/03 10/20\n"
        "not a dat line\n"
        "2026/09/03 99/99\n"
        "2026/13/40 1/1\n";
    auto res = app::parse_history_dat(text);
    CHECK_EQ(res.rows.size(), static_cast<size_t>(2));
    CHECK_EQ(res.bad, 2);
    // 按日升序: 09-03 在前; 重复日期取最后一行(99/99), KB × 1024。
    CHECK_EQ(res.rows[0].date, std::string("2026-09-03"));
    CHECK_EQ(res.rows[0].up, static_cast<std::int64_t>(99 * 1024));
    CHECK_EQ(res.rows[0].down, static_cast<std::int64_t>(99 * 1024));
    CHECK_EQ(res.rows[1].date, std::string("2026-09-04"));
    CHECK_EQ(res.rows[1].up, static_cast<std::int64_t>(100 * 1024));
    CHECK_EQ(res.rows[1].down, static_cast<std::int64_t>(200 * 1024));
}

void test_dat_boundary() {
    // 空文本: rows=0 bad=0。
    auto empty = app::parse_history_dat("");
    CHECK(empty.rows.empty());
    CHECK_EQ(empty.bad, 0);

    // 两行 lines: 头与空行均忽略。
    auto lines_two = app::parse_history_dat("lines: 3\n\nlines: 4\n2026/09/04 5/6\n");
    CHECK_EQ(lines_two.rows.size(), size_t(1));
    CHECK_EQ(lines_two.bad, 0);

    // scale 入参非默认: 按 1000 换算。
    auto scaled = app::parse_history_dat("2026/09/04 7/8\n", 1000);
    CHECK_EQ(scaled.rows[0].up, 7000);
    CHECK_EQ(scaled.rows[0].down, 8000);

    // 多列行 / 少列行落坏行, 不计 rows。
    auto ragged = app::parse_history_dat("2026/09/04 1/2/3\n2026/09/03 4\n");
    CHECK(ragged.rows.empty());
    CHECK_EQ(ragged.bad, 2);

    // 数字超 int64: 归坏行, 不抛异常。
    auto huge = app::parse_history_dat("2026/09/04 99999999999999999999999999/1\n");
    CHECK(huge.rows.empty());
    CHECK_EQ(huge.bad, 1);
}

void test_parse_tsv() {
    const std::string text = std::string("# schema=1\n") + std::string(kTsvHeader) + "\n" +
                             tsv_row("2026-09-03", "100", "200", "10", "20", "90", "180", "1", "12.5",
                                     "imported") +
                             "\n" +
                             tsv_row("2026-09-04", "300", "400", "-", "-", "300", "400", "0", "0",
                                     "wan_unavailable") +
                             "\n";
    auto res = app::parse_history_tsv(text);
    CHECK_EQ(res.bad, 0);
    CHECK_EQ(res.rows.size(), static_cast<size_t>(2));
    const auto& a = res.rows[0];
    CHECK_EQ(a.date, std::string("2026-09-03"));
    CHECK_EQ(a.total_up.value(), 100);
    CHECK_EQ(a.wan_up.value(), 10);
    CHECK_EQ(a.lan_down.value(), 180);
    CHECK_EQ(a.gap_count, 1);
    CHECK_EQ(a.gap_seconds, 12.5);
    CHECK(a.imported);
    CHECK(!a.wan_unavailable);
    const auto& b = res.rows[1];
    CHECK(!b.wan_up);
    CHECK(!b.wan_down);
    CHECK_EQ(b.lan_up.value(), 300);
    CHECK(b.wan_unavailable);

    // schema 过高: 拒读不返行。
    const std::string too_new = std::string("# schema=2\n") + std::string(kTsvHeader) + "\n";
    auto res2 = app::parse_history_tsv(too_new);
    CHECK(res2.rows.empty());
    CHECK(res2.meta.schema_too_new);
    CHECK(!res2.meta.error.empty());

    // 列头不匹配: 拒读。
    const std::string bad_header = "# schema=1\ndate\tfoo\tbar\n";
    auto res3 = app::parse_history_tsv(bad_header);
    CHECK(res3.rows.empty());
    CHECK(!res3.meta.error.empty());
}

void test_tsv_matrix() {
    const std::string head = std::string("# schema=1\n") + std::string(kTsvHeader) + "\n";

    // 9 列 / 11 列: 坏行跳过。
    auto cols = app::parse_history_tsv(head + "2026-09-03\t1\t2\t3\t4\t5\t6\t7\t8\n" +
                                       "2026-09-04\t1\t2\t3\t4\t5\t6\t7\t8\t9\t10\t11\n");
    CHECK(cols.rows.empty());
    CHECK_EQ(cols.bad, 2);

    // 非数字字节 abc。
    auto nonnum = app::parse_history_tsv(head +
                                         tsv_row("2026-09-03", "abc", "200", "-", "-", "300", "400",
                                                 "0", "0", "") +
                                         "\n");
    CHECK(nonnum.rows.empty());
    CHECK_EQ(nonnum.bad, 1);

    // 非法日期。
    auto baddate = app::parse_history_tsv(head +
                                          tsv_row("2026-13-01", "10", "20", "-", "-", "30", "40", "0",
                                                  "0", "") +
                                          "\n");
    CHECK(baddate.rows.empty());
    CHECK_EQ(baddate.bad, 1);

    // gap 非数字: 尾缀杂质归坏行。
    auto gapbad = app::parse_history_tsv(head +
                                          tsv_row("2026-09-03", "10", "20", "-", "-", "30", "40", "12x",
                                                  "0", "") +
                                          "\n" +
                                          tsv_row("2026-09-04", "10", "20", "-", "-", "30", "40", "0",
                                                  "12.5abc", "") +
                                          "\n");
    CHECK(gapbad.rows.empty());
    CHECK_EQ(gapbad.bad, 2);

    // 重复日期: 末行覆盖。
    auto dup = app::parse_history_tsv(head +
                                      tsv_row("2026-09-03", "10", "20", "-", "-", "30", "40", "0", "0",
                                              "") +
                                      "\n" +
                                      tsv_row("2026-09-03", "90", "80", "-", "-", "70", "60", "0", "0",
                                              "") +
                                      "\n");
    CHECK_EQ(dup.rows.size(), size_t(1));
    CHECK_EQ(dup.rows[0].total_up.value(), 90);
    CHECK_EQ(dup.rows[0].total_down.value(), 80);

    // 首行缺 # schema=: 非 tsv 形态, meta.error。
    auto noschema = app::parse_history_tsv("2026/09/03 1/2\n");
    CHECK(noschema.rows.empty());
    CHECK(!noschema.meta.error.empty());

    // 仅 schema 行、缺列头: meta.error。
    auto nohead = app::parse_history_tsv("# schema=1\n");
    CHECK(nohead.rows.empty());
    CHECK(!nohead.meta.error.empty());

    // schema=0(非过高): 继续走列头校验并可正常解析。
    auto schema0 = app::parse_history_tsv(
        "# schema=0\n" + std::string(kTsvHeader) + "\n" +
        tsv_row("2026-09-03", "10", "20", "-", "-", "30", "40", "0", "0", "") + "\n");
    CHECK_EQ(schema0.meta.schema, 0);
    CHECK_EQ(schema0.rows.size(), size_t(1));

    // 双 flag 置位 + 未知 flag 忽略。
    auto flags = app::parse_history_tsv(
        head + tsv_row("2026-09-03", "10", "20", "1", "2", "30", "40", "0", "0",
                       "imported,wan_unavailable,bogus") +
        "\n");
    CHECK(flags.rows[0].imported);
    CHECK(flags.rows[0].wan_unavailable);

    // CRLF / 尾随空行 / UTF-8 BOM: 正常解析。
    const std::string bom = "\xEF\xBB\xBF";
    auto crlf = app::parse_history_tsv(
        bom + "# schema=1\r\n" + std::string(kTsvHeader) + "\r\n" +
        tsv_row("2026-09-03", "10", "20", "-", "-", "30", "40", "0", "0", "") + "\r\n\r\n");
    CHECK_EQ(crlf.rows.size(), size_t(1));
    CHECK_EQ(crlf.bad, 0);
}

std::vector<app::DayRow> sample_rows() {
    std::vector<app::DayRow> rows;
    app::DayRow a;
    a.date = "2026-09-03";
    a.total_up = 100;
    a.total_down = 200;
    a.wan_up = 10;
    a.wan_down = 20;
    a.lan_up = 90;
    a.lan_down = 180;
    rows.push_back(a);
    app::DayRow b;
    b.date = "2026-09-04";
    b.total_up = 300;
    b.total_down = 400;
    b.lan_up = 300;
    b.lan_down = 400;
    rows.push_back(b);
    return rows;
}

void test_aggregate() {
    const auto rows = sample_rows();

    // 跟随口径 wan: 今日 wan 不可用 -> 退回总量, fallback=true, family=total。
    auto day_wan = app::aggregate_series(rows, "day", "wan", "2026-09-04", "wan");
    CHECK(day_wan.available);
    CHECK(day_wan.fallback);
    CHECK_EQ(day_wan.family, std::string("total"));
    CHECK_EQ(day_wan.up.value(), 300);
    CHECK_EQ(day_wan.down.value(), 400);

    // 指名 lan 今日可用, 不 fallback。
    auto day_lan = app::aggregate_series(rows, "day", "lan", "2026-09-04", "wan");
    CHECK(day_lan.available);
    CHECK(!day_lan.fallback);
    CHECK_EQ(day_lan.family, std::string("lan"));

    // 指名族不可用: family=wan 且 caliber=total(不触发跟随退回), 今日 wan 缺 -> available=false。
    auto named = app::aggregate_series(rows, "day", "wan", "2026-09-04", "total");
    CHECK(!named.available);
    CHECK(!named.up);

    // month 窗口: total 非严格(缺某日计 0), 求和两天; lan 严格, 月内缺 01/02 -> 整窗不可用。
    auto month_total = app::aggregate_series(rows, "month", "total", "2026-09-04", "wan");
    CHECK(month_total.available);
    CHECK_EQ(month_total.up.value(), 400);
    CHECK_EQ(month_total.down.value(), 600);
    auto month_lan = app::aggregate_series(rows, "month", "lan", "2026-09-04", "wan");
    CHECK(!month_lan.available);
}

void test_aggregate_windows() {
    // 7D 滚动窗: 2026-09-04 回看 08-29..09-04, 含跨月早期行 08-30。
    std::vector<app::DayRow> rows;
    app::DayRow early;
    early.date = "2026-08-30";
    early.total_up = 100;
    early.total_down = 200;
    rows.push_back(early);
    app::DayRow today;
    today.date = "2026-09-04";
    today.total_up = 300;
    today.total_down = 400;
    rows.push_back(today);
    auto week = app::aggregate_series(rows, "7D", "total", "2026-09-04", "wan");
    CHECK(week.available);
    CHECK_EQ(week.up.value(), 400);
    CHECK_EQ(week.down.value(), 600);

    // 跨年窗口: 2026-01-03 的 7D = 2025-12-28..2026-01-03, 含 2025-12-30。
    std::vector<app::DayRow> cross;
    app::DayRow old;
    old.date = "2025-12-30";
    old.total_up = 50;
    old.total_down = 60;
    cross.push_back(old);
    app::DayRow ny;
    ny.date = "2026-01-03";
    ny.total_up = 70;
    ny.total_down = 80;
    cross.push_back(ny);
    auto year = app::aggregate_series(cross, "7D", "total", "2026-01-03", "wan");
    CHECK(year.available);
    CHECK_EQ(year.up.value(), 120);
    CHECK_EQ(year.down.value(), 140);

    // 非法 period: 抛 invalid_argument。
    CHECK(throws_invalid_period("7x"));
    CHECK(throws_invalid_period("0D"));

    // 别名归一: "1d"/"D" -> day。
    auto alias1 = app::aggregate_series(rows, "1d", "total", "2026-09-04", "wan");
    CHECK_EQ(alias1.up.value(), 300);
    auto alias2 = app::aggregate_series(rows, "D", "total", "2026-09-04", "wan");
    CHECK_EQ(alias2.up.value(), 300);

    // 空 rows: total 非严格, 窗口缺日记 0 -> available, 0 值; lan 严格 -> 不可用。
    auto empty_total = app::aggregate_series({}, "day", "total", "2026-09-04", "wan");
    CHECK(empty_total.available);
    CHECK_EQ(empty_total.up.value(), 0);
    CHECK_EQ(empty_total.down.value(), 0);
    auto empty_lan = app::aggregate_series({}, "day", "lan", "2026-09-04", "wan");
    CHECK(!empty_lan.available);
}

void test_caliber_bundle() {
    const auto rows = sample_rows();
    const auto bundle = app::caliber_bundle(rows, "2026-09-04", "wan");

    CHECK_EQ(bundle["caliber"], std::string("wan"));
    CHECK(bundle["wan_available"].get<bool>());
    CHECK(bundle.contains("fallback"));
    CHECK_EQ(bundle["gap_count"], 0);
    CHECK_EQ(bundle["gap_seconds"].get<double>(), 0.0);

    const auto& today = bundle["today"];
    CHECK(today["total_up"].is_number());
    CHECK_EQ(today["total_up"].get<std::int64_t>(), 300);
    CHECK(today["wan_up"].is_null());
    CHECK(today.contains("caliber"));
    CHECK(today.contains("fallback"));
    CHECK(today.contains("available"));

    const auto& series = bundle["series"];
    CHECK_EQ(series.size(), size_t(2));
    const auto& item = series[0];
    for (const char* key : {"date", "up", "down", "total_up", "total_down", "wan_up", "wan_down",
                           "lan_up", "lan_down", "gap_count", "gap_seconds", "imported",
                           "wan_unavailable"}) {
        CHECK(item.contains(key));
    }

    // 轮询投影: 摘掉 series, 其余标量段与束逐字段全等。
    const auto poll = app::project_poll_caliber(bundle);
    CHECK(!poll.contains("series"));
    for (auto it = bundle.begin(); it != bundle.end(); ++it) {
        const std::string key = it.key();
        if (key == "series") continue;
        CHECK(poll.contains(key));
        CHECK(poll[key] == it.value());
    }
    CHECK_EQ(poll["caliber"], std::string("wan"));
    CHECK(poll["today"].contains("available"));
}

void test_bundle_boundary() {
    // rows 不含 today_iso: today_row=null 分支。
    std::vector<app::DayRow> rows;
    app::DayRow old;
    old.date = "2026-09-03";
    old.total_up = 100;
    old.total_down = 200;
    old.lan_up = 90;
    rows.push_back(old);
    const auto bundle = app::caliber_bundle(rows, "2026-09-04", "wan");
    CHECK_EQ(bundle["gap_count"], 0);
    CHECK_EQ(bundle["gap_seconds"].get<double>(), 0.0);
    const auto& today = bundle["today"];
    CHECK(today["total_up"].is_null());
    CHECK(today["total_down"].is_null());
    CHECK(today["wan_up"].is_null());
    CHECK(today["wan_down"].is_null());
    CHECK(today["lan_up"].is_null());
    CHECK(today["lan_down"].is_null());

    // 今日行缺数字段: 透传 null。
    app::DayRow partial;
    partial.date = "2026-09-04";
    partial.total_up = 300;  // total_down / lan_up / lan_down / down 留空
    std::vector<app::DayRow> partial_rows{partial};
    const auto pb = app::caliber_bundle(partial_rows, "2026-09-04", "wan");
    CHECK(pb["today"]["total_down"].is_null());
    CHECK(pb["today"]["lan_up"].is_null());
    CHECK(pb["today"]["lan_down"].is_null());

    // 全 None 行: wan_available=false。
    std::vector<app::DayRow> none_rows;
    app::DayRow none_row;
    none_row.date = "2026-09-04";
    none_rows.push_back(none_row);
    const auto nb = app::caliber_bundle(none_rows, "2026-09-04", "wan");
    CHECK(!nb["wan_available"].get<bool>());

    // 非对象入参: 原样透传。
    const auto passthrough = app::project_poll_caliber(Json::array());
    CHECK(passthrough.is_array());
}

void test_reader() {
    auto_qb::test::ScopedTempDir dir("history-reader");

    fs::path dat = dir / "history.dat";
    {
        std::ofstream f(dat);
        f << "lines: 1\n2026/09/04 100/200\n";
    }
    auto ok = app::read_source_series(dat.string());
    CHECK_EQ(ok.rows.size(), size_t(1));
    CHECK(!ok.fail);

    // 读不到文件 -> dat_missing, 不抛异常; text/log 含路径与原因片段。
    const fs::path missing = dir / "nope.dat";
    auto miss = app::read_source_series(missing.string());
    CHECK(miss.rows.empty());
    CHECK(miss.fail.has_value());
    CHECK_EQ(miss.fail->code, std::string(app::CODE_DAT_MISSING));
    CHECK(miss.fail->log.find(missing.string()) != std::string::npos);
    CHECK(!miss.fail->text.empty());

    // 无有效记录 -> dat_empty; text/log 含路径片段。
    fs::path empty = dir / "empty.dat";
    {
        std::ofstream f(empty);
        f << "garbage line\n";
    }
    auto blank = app::read_source_series(empty.string());
    CHECK(blank.rows.empty());
    CHECK(blank.fail.has_value());
    CHECK_EQ(blank.fail->code, std::string(app::CODE_DAT_EMPTY));
    CHECK(blank.fail->log.find(empty.string()) != std::string::npos);

    // tsv schema 过高 -> dat_empty 格式不可用。
    fs::path tsv = dir / "history.tsv";
    {
        std::ofstream f(tsv);
        f << "# schema=2\n";
    }
    auto bad = app::read_source_series(tsv.string());
    CHECK(bad.rows.empty());
    CHECK(bad.fail.has_value());
    CHECK_EQ(bad.fail->code, std::string(app::CODE_DAT_EMPTY));

    // 无扩展名但首行 # schema=: 合法 tsv 经 reader 读出 rows。
    fs::path noext = dir / "history_noext";
    {
        std::ofstream f(noext);
        f << "# schema=1\n" << kTsvHeader << "\n"
          << tsv_row("2026-09-03", "10", "20", "-", "-", "30", "40", "0", "0", "") << "\n";
    }
    auto by_head = app::read_source_series(noext.string());
    CHECK_EQ(by_head.rows.size(), size_t(1));
    CHECK(!by_head.fail);

    // 目录当文件读: dat_missing, 不抛异常。
    auto as_dir = app::read_source_series(dir.string());
    CHECK(as_dir.rows.empty());
    CHECK(as_dir.fail.has_value());
    CHECK_EQ(as_dir.fail->code, std::string(app::CODE_DAT_MISSING));

    // .tsv 扩展名下装 dat 文本: 归 dat_empty。
    fs::path tsv_dat = dir / "mismatch.tsv";
    {
        std::ofstream f(tsv_dat);
        f << "2026/09/04 100/200\n";
    }
    auto mismatch = app::read_source_series(tsv_dat.string());
    CHECK(mismatch.rows.empty());
    CHECK(mismatch.fail.has_value());
    CHECK_EQ(mismatch.fail->code, std::string(app::CODE_DAT_EMPTY));
}

}  // namespace

int main() {
    test_parse_dat();
    test_dat_boundary();
    test_parse_tsv();
    test_tsv_matrix();
    test_aggregate();
    test_aggregate_windows();
    test_caliber_bundle();
    test_bundle_boundary();
    test_reader();
    return auto_qb::test::finish("traffic_history_curves");
}
