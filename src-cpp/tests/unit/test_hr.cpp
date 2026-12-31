#include "test_framework.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/hr/adapters.hpp"
#include "auto_qb/hr/bencode.hpp"
#include "auto_qb/hr/module.hpp"
#include "auto_qb/hr/parse.hpp"
#include "auto_qb/hr/store.hpp"
#include "auto_qb/hr/wave.hpp"

namespace {

using namespace auto_qb::hr;
namespace contracts = auto_qb::contracts;
namespace platform = auto_qb::platform;

std::string base64_decode(const std::string& in) {
    static const std::string chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string out;
    int val = 0, bits = -8;
    for (char c : in) {
        if (c == '=') break;
        auto pos = chars.find(c);
        if (pos == std::string::npos) continue;
        val = (val << 6) + static_cast<int>(pos);
        bits += 6;
        if (bits >= 0) {
            out.push_back(static_cast<char>((val >> bits) & 0xFF));
            bits -= 8;
        }
    }
    return out;
}

struct TempDir {
    std::filesystem::path path;
    explicit TempDir(const std::string& name)
        : path(auto_qb::test::make_temp_dir("auto_qb_hr_" + name)) {}
    ~TempDir() { std::error_code ec; std::filesystem::remove_all(path, ec); }
};

class FakeFetcher : public HrFetcherPort {
public:
    std::map<std::string, HrFetchResponse> pages;
    std::vector<std::string> calls;
    HrFetchResponse fetch_text(const std::string& url) override {
        calls.push_back(url);
        auto it = pages.find(url);
        if (it != pages.end()) return it->second;
        HrFetchResponse resp;
        resp.ok = false;
        resp.status = 404;
        resp.error = "missing fixture " + url;
        return resp;
    }
};

std::string make_row(int tid, const std::string& name, const std::string& done, const std::string& remain = "1:00:00",
                     const std::string& extra_cols = "") {
    return "<tr><td>" + std::to_string(tid) + "</td><td>" + name + "</td><td>0.00 KB</td><td>27.34 GB</td>"
           "<td>0.000</td><td>2:42:17</td><td>" + done + "</td><td>" + remain + "</td>" + extra_cols + "</tr>";
}

std::string make_page(const std::vector<std::pair<int, std::string>>& rows, bool next = false, int maxpage = 0,
                      int currentpage = 0) {
    std::string html = "<html><body><table><tr><td class=\"embedded\"><table><tr>"
                       "<td>HR编号</td><td>种子名称</td><td>上传量</td><td>下载量</td><td>分享率</td>"
                       "<td>还需做种时间</td><td>完成时间</td><td>剩余达标时间</td><td>20000魔力值免罪</td></tr>";
    for (const auto& [tid, done] : rows) html += make_row(tid, "NAME-" + std::to_string(tid), done);
    html += "</table></td></tr></table>";
    if (next) html += "<a href=\"myhr.php?page=2\">下一页</a>";
    else html += "<font><b>下一页</b></font>";
    if (maxpage > 0) html += "<script>var maxpage=" + std::to_string(maxpage) + "; var currentpage=" + std::to_string(currentpage) + ";</script>";
    html += "</body></html>";
    return html;
}

std::string make_carpt_page(const std::vector<std::pair<int, int>>& rows, bool next = false) {
    std::string html = "<table><tr><td>H&R ID</td><td>种子名称</td><td>上传量</td><td>下载量</td><td>分享率</td>"
                       "<td>还需做种时间</td><td>下载完成时间</td><td>剩余考察时间</td><td>备注</td><td>操作</td></tr>";
    for (const auto& [hr_id, seed_id] : rows) {
        html += "<tr><td>" + std::to_string(hr_id) + "</td><td><a href=\"details.php?id=" + std::to_string(seed_id) +
                "\">CAR-NAME</a></td><td>1.00 GB</td><td>2.00 GB</td><td>0.500</td><td>1:00:00</td>"
                "<td>2026-09-22 04:34</td><td>2天01:02:03</td><td></td><td></td></tr>";
    }
    html += "</table>";
    if (next) html += "<a href=\"myhr.php?status=1&page=2\">下一页</a>";
    return html;
}

void test_bencode() {
    const std::string b64 =
        "ZDg6YW5ub3VuY2UyNTpodHRwOi8vdC5leGFtcGxlL2Fubm91bmNlNDppbmZvZDY6bGVuZ3RoaTVlNDpuYW1lNTphLmJp"
        "bjEyOnBpZWNlIGxlbmd0aGkxNjM4NGU2OnBpZWNlczIwOgAAAAAAAAAAAAAAAAAAAAAAAAAAZWU=";
    std::string data = base64_decode(b64);
    auto res = compute_infohashes(data);
    CHECK_EQ(res.v1, std::string("3cc95307628a6ee049939b7fe016c05785e95bf7"));
    CHECK_EQ(res.v2, std::string("d3fa2e18585e3be68da3c9bd54bd8abc47d48e18b54644b965b0c95a8d4fa033"));
    CHECK_EQ(torrent_display_name(res.info), std::string("a.bin"));
    auto span = info_span(data);
    CHECK_EQ(sha1_hex(data.substr(span.first, span.second - span.first)), res.v1);

    // second pinned vector + trailing private key
    const std::string b64_2 =
        "ZDg6YW5ub3VuY2UyNTpodHRwOi8vdC5leGFtcGxlL2Fubm91bmNlNzpjb21tZW50MjI6aHItZXhwZXJpbWVudCBz"
        "ZWxmdGVzdDQ6aW5mb2Q2Omxlbmd0aGkxMDQ4NTc2ZTQ6bmFtZTEwOua1i+ivlS5iaW4xMjpwaWVjZSBsZW5ndGhpMjYy"
        "MTQ0ZTY6cGllY2VzMjA6AAECAwQFBgcICQoLDA0ODxAREhNlNzpwcml2YXRlaTFlZQ==";
    auto res2 = compute_infohashes(base64_decode(b64_2));
    CHECK_EQ(res2.v1, std::string("786b051887df6be782953b6d43ec9da57525bad5"));
    CHECK_EQ(res2.v2, std::string("5a45147916aa9f8920c5737a65e54a4363a9cac397427d108a851bc78838ce93"));
    CHECK_EQ(torrent_display_name(res2.info), std::string("测试.bin"));

    auto simple = bdecode("d1:ai1e1:bl1:xee");
    CHECK(simple.first.is_dict());
    CHECK_EQ(bdecode("i42e").first.as_int(), 42LL);
    CHECK_EQ(bdecode("5:hello").first.as_bytes(), std::string("hello"));
    CHECK_EQ(bdecode("i-17e").first.as_int(), -17LL);
    CHECK_EQ(bdecode("li1e3:abce").second, static_cast<std::size_t>(10));
    CHECK_EQ(bdecode_skip("l1:ae", 0), static_cast<std::size_t>(5));

    auto rejects = [](const std::string& bad) {
        try { (void)compute_infohashes(bad); return false; } catch (const BencodeError&) { return true; }
    };
    CHECK(rejects("i1e"));
    CHECK(rejects("d1:a5:abce"));
    CHECK(rejects("d4:infoi01ee"));
    CHECK(rejects("d4:infoi-0ee"));
    CHECK(rejects("d4:infoi1ee"));
    CHECK(rejects("d4:infoli1ee"));
    CHECK(rejects(""));
    CHECK(rejects("x"));
    CHECK(rejects("d"));
    CHECK(rejects("d1:ai1ee"));
    bool threw = false;
    try { bdecode("i007e"); } catch (const BencodeError&) { threw = true; }
    CHECK(threw);
    threw = false;
    try { bdecode("i-0e"); } catch (const BencodeError&) { threw = true; }
    CHECK(threw);
    threw = false;
    try { bdecode("03:abc"); } catch (const BencodeError&) { threw = true; }
    CHECK(threw);
    threw = false;
    try { bdecode("l" + std::string(200, 'l') + std::string(200, 'e')); } catch (const BencodeError&) { threw = true; }
    CHECK(threw);
    threw = false;
    try { bdecode("d4:infoxe"); } catch (const BencodeError&) { threw = true; }
    CHECK(threw);
    CHECK_EQ(torrent_display_name(BValue(BValue::Dict{})), std::string(""));
}

void test_parse_numeric() {
    CHECK_EQ(parse_size("27.34 GB").value(), static_cast<long long>(27.34 * 1024 * 1024 * 1024));
    CHECK_EQ(parse_size("0.00 KB").value(), 0LL);
    CHECK_EQ(parse_size("1,024 MB").value(), 1024LL * 1024 * 1024);
    CHECK_EQ(parse_size("1.5 GiB").value(), static_cast<long long>(1.5 * 1024 * 1024 * 1024));
    CHECK(!parse_size("2.5T").has_value());
    CHECK(!parse_size("").has_value());

    CHECK_EQ(parse_duration("2:42:17").value(), 2LL * 3600 + 42 * 60 + 17);
    CHECK_EQ(parse_duration("9天06:05:11").value(), 9LL * 86400 + 6 * 3600 + 5 * 60 + 11);
    CHECK_EQ(parse_duration("10:00").value(), 600LL);
    CHECK_EQ(parse_duration("2D").value(), 2LL * 86400);
    CHECK(!parse_duration("0天").has_value());
    CHECK(!parse_duration("1:2:3:4").has_value());
    CHECK(!parse_duration("aa:bb").has_value());

    CHECK(std::fabs(parse_ratio("6.212").value() - 6.212) < 1e-9);
    CHECK(!parse_ratio("∞").has_value());
    CHECK_EQ(parse_datetime("2026-09-22 04:34:25").value(), std::string("2026-09-22 04:34:25"));
    CHECK_EQ(parse_datetime("2026-09-22 04:34").value(), std::string("2026-09-22 04:34:00"));
    CHECK_EQ(parse_datetime("2026-09-22").value(), std::string("2026-09-22 00:00:00"));
    CHECK(!parse_datetime("昨天").has_value());
    CHECK(!parse_datetime("2026-02-30").has_value());
}

void test_parse_html() {
    std::string html = "<table><tr><td class=\"embedded\"><table>"
                       "<tr><td>HR编号</td><td>种子名称</td><td>需做种</td></tr>"
                       "<tr><td>313852</td><td><a href=\"download.php?id=99\">Show</a></td><td>2:42:17</td></tr>"
                       "</table></td></tr></table><a href=\"myhr.php?page=2\">下一页</a>";
    Table t = extract_table(html, "HR编号");
    CHECK_EQ(t.columns.size(), static_cast<std::size_t>(3));
    CHECK_EQ(t.rows.size(), static_cast<std::size_t>(1));
    CHECK_EQ(cell_text(t.rows[0].cells[0]), std::string("313852"));
    CHECK_EQ(t.rows[0].cells[1].hrefs.size(), static_cast<std::size_t>(1));
    CHECK(has_next_page(html));
    CHECK(!has_next_page("<font><b>下一页</b></font>"));
    CHECK(has_next_page("<a href=\"myhr.php?page=2\">下一页</a>", "myhr.php"));
    CHECK(extract_table("<table><tr><td>改版</td></tr></table>", "HR编号").columns.empty());

    CHECK_EQ(page_bounds("<b>1&nbsp;-&nbsp;50</b>").value().first, 1);
    CHECK_EQ(page_bounds("<b>51 - 77</b>").value().second, 77);
    CHECK(!page_bounds("<b>none</b>").has_value());
    auto marks = page_javascript_marks("<script>var maxpage=4; var currentpage=2;</script>");
    CHECK_EQ(marks.value().first, 4);
    CHECK_EQ(marks.value().second, 2);

    auto ov = order_violations({10.0, 9.0, 8.0, std::nullopt});
    CHECK(ov.ok && ov.direction == "desc" && ov.inversions == 0 && ov.total == 4);
    auto bad = order_violations({10.0, 8.0, 9.0});
    CHECK(bad.direction == "desc" && bad.inversions == 1 && bad.first_at == 2 && !bad.ok);
    auto asc = order_violations({1.0, 2.0, 3.0});
    CHECK(asc.ok && asc.direction == "asc");
    auto equal = order_violations({1.0, 1.0, 1.0});
    CHECK(!equal.ok && equal.direction.empty() && equal.inversions == 0);
    auto insufficient = order_violations({1.0, std::nullopt});
    CHECK(insufficient.insufficient && insufficient.comparable == 1 && insufficient.total == 2);
    CHECK(cross_page_violation({10.0, 9.0}, {11.0, 7.0}, "desc"));
    CHECK(!cross_page_violation({10.0, 9.0}, {8.0, 7.0}, "desc"));
    CHECK(!cross_page_violation({10.0, 9.0}, {9.0}, "desc"));
    CHECK(cross_page_violation({1.0, 2.0}, {1.5}, "asc"));
    CHECK(!cross_page_violation({1.0, 2.0}, {2.5}, "asc"));
    CHECK(!cross_page_violation({1.0}, {2.0}, "asc"));
    CHECK(!cross_page_violation({}, {1.0}, "desc"));
}

void test_adapters() {
    HrAdapterConfig conf;
    conf.site = "btschool";
    conf.hr_page_url = "https://pt.example/myhr.php";
    conf.download_path = "/download.php?id={id}";
    BtschoolAdapter bt(conf);
    CHECK_EQ(bt.page_url("A", 1), std::string("https://pt.example/myhr.php?hrtype=A"));
    CHECK_EQ(bt.page_url("B", 2), std::string("https://pt.example/myhr.php?hrtype=B&page=2"));
    CHECK_EQ(bt.download_url(42), std::string("https://pt.example/download.php?id=42"));
    CHECK(bt.looks_like_login("<form name=\"password\"></form>"));
    CHECK(!bt.looks_like_login("<td>HR编号</td>name=\"password\""));
    CHECK(bt.looks_like_challenge("Just a Moment..."));

    ParsedScope p = bt.parse_page("A", make_page({{313852, "2026-09-22 04:34:25"}, {313997, "2026-09-21 04:34:25"}}, true));
    CHECK(p.header_found && p.has_next && p.row_count == 2);
    CHECK_EQ(p.entries[0].tid, 313852);
    CHECK_EQ(p.entries[0].uploaded_bytes.value(), 0LL);
    CHECK_EQ(p.entries[0].downloaded_bytes.value(), static_cast<long long>(27.34 * 1024 * 1024 * 1024));
    CHECK_EQ(p.entries[0].need_seed_seconds.value(), 2LL * 3600 + 42 * 60 + 17);
    CHECK_EQ(p.entries[0].done_iso.value(), std::string("2026-09-22 04:34:25"));
    CHECK_EQ(p.entries[0].lane, std::string("A"));
    CHECK_EQ(p.missing_field_rate, 0.0);

    ParsedScope revised = bt.parse_page("A", "<table><tr><td>改版</td></tr></table>");
    CHECK(!revised.header_found && revised.scope == "A");
    ParsedScope empty = bt.parse_page("A", make_page({}, false));
    CHECK(empty.header_found && empty.row_count == 0 && !empty.has_next);

    ParsedScope missing = bt.parse_page("A",
        "<table><tr><td>HR编号</td><td>种子名称</td><td>还需做种时间</td><td>剩余达标时间</td></tr>"
        "<tr><td>1</td><td>X</td><td></td><td>1:00:00</td></tr>"
        "<tr><td>2</td><td>Y</td><td>1:00:00</td><td>2:00:00</td></tr></table>");
    CHECK_EQ(missing.missing_field_rate, 0.5);
    ParsedScope footer = bt.parse_page("A",
        "<table><tr><td>HR编号</td><td>种子名称</td><td>还需做种时间</td><td>剩余达标时间</td></tr>"
        "<tr><td>1</td><td>X</td><td>1:00:00</td><td>1:00:00</td></tr><tr><td>共 1 行</td></tr></table>");
    CHECK_EQ(footer.row_count, 1);

    HrAdapterConfig car_conf = conf;
    car_conf.site = "carpt";
    CarptAdapter car(car_conf);
    CHECK_EQ(car.page_url("B", 1), std::string("https://pt.example/myhr.php?status=2"));
    CHECK_EQ(car.page_url("C", 3), std::string("https://pt.example/myhr.php?status=3&page=3"));
    ParsedScope cp = car.parse_page("A", make_carpt_page({{8017746, 173107}}, true));
    CHECK(cp.header_found && cp.has_next && cp.row_count == 1);
    CHECK_EQ(cp.entries[0].tid, 8017746);
    CHECK_EQ(cp.entries[0].dl_id.value(), 173107);
    CHECK_EQ(cp.entries[0].done_iso.value(), std::string("2026-09-22 04:34:00"));
    CHECK_EQ(cp.entries[0].remain_seconds.value(), 2LL * 86400 + 3600 + 123);
    CHECK(car.looks_like_login("takelogin.php"));
    CHECK(!car.looks_like_login("<td>H&R ID</td>takelogin.php"));
    ParsedScope cempty = car.parse_page("A",
        "<table><tr><td>H&R ID</td><td>种子名称</td><td>还需做种时间</td><td>剩余考察时间</td></tr></table>");
    CHECK(cempty.header_found && cempty.row_count == 0);
    ParsedScope ctask = car.parse_page("B",
        "<table><tr><td>H&R ID</td><td>种子名称</td><td>还需做种时间</td><td>剩余考察时间</td><td>操作</td></tr>"
        "<tr><td>7</td><td><a href=\"details.php?id=55\">X</a></td><td>---</td><td>---</td><td></td></tr></table>");
    CHECK_EQ(ctask.row_count, 1);
    CHECK_EQ(ctask.missing_field_rate, 0.0);
    CHECK(!ctask.entries[0].remain_seconds.has_value());
    CHECK(!car.parse_page("A", "<table><tr><td>改版</td></tr></table>").header_found);

    auto counter_html = [](const std::string& inner) {
        return "<font class=\"color_bonus\">H&amp;R: </font>[" + inner + "</a>";
    };
    auto nums = header_hr_numbers("<font class=\"color_bonus\">&nbsp;H&amp;R:</font><a href=\"x\">1/<span style=\"color:red;font-weight:bold\">0</span></a>");
    CHECK(nums.has_value() && nums->size() == 2 && (*nums)[0] == 1 && (*nums)[1] == 0);
    auto three = car.parse_counters("<font class=\"color_bonus\">H&amp;R: </font><a href=\"myhr.php\">0/<font style=\"color:red\">2</font>/20</a>");
    CHECK_EQ(three["A"], 0);
    CHECK_EQ(three["C"], 2);
    CHECK(!three.count("B"));
    auto two = bt.parse_counters("<font class=\"color_bonus\">&nbsp;H&amp;R:</font><a href=\"myhr.php\">2/<span style=\"color:red\">0</span></a>");
    CHECK_EQ(two["A"], 2);
    CHECK_EQ(two["C"], 0);
    CHECK(car.parse_counters(counter_html("1/2")).empty());  // arity mismatch degrades empty
    CHECK(bt.parse_counters("<html>no counter</html>").empty());
    NexusPhpAdapter plain(conf);
    CHECK(plain.parse_counters("<font class=\"color_bonus\">&nbsp;H&amp;R:</font><a>1/0</a>").empty());
    CHECK(available_adapters().size() == 3);
    CHECK(build_adapter("carpt", conf) != nullptr);
    CHECK(build_adapter("unknown-adapter", conf) == nullptr);
}

void test_store_and_module() {
    TempDir tmp("store");
    HrSiteStore store(tmp.path.string(), "btschool");
    CHECK_EQ(store.path().string(), (tmp.path / "hr" / "btschool.json").string());
    CHECK_EQ(hr_dir(tmp.path.string() + "/"), tmp.path / "hr");

    HrReadResult empty = store.read();
    CHECK(!empty.found && !empty.corrupt);

    HrSiteData data;
    HrEntry e;
    e.tid = 42;
    e.name = "测试";
    e.lane = "A";
    e.remain_seconds = 0;
    e.done_iso = "2026-09-22 04:34:25";
    data.index[42] = e;
    data.wave.wave_ts = 100.0;
    data.empty_confirmed_at = 0.0;
    HrLaneState st;
    st.lane = "A";
    st.status = "ok";
    st.pages = 1;
    st.rows = 1;
    st.full_depth = true;
    data.wave.lanes["A"] = st;
    CHECK(store.write(data, 200.0, "abcdefghijk"));
    CHECK_EQ(data.revision, 1LL);
    CHECK_EQ(data.schema_version, 2);
    CHECK(!std::filesystem::exists(store.backup_path()));  // 首次写入无旧版可备份
    HrReadResult rd = store.read();
    CHECK(rd.found && !rd.corrupt);
    CHECK_EQ(rd.data.index.at(42).name, std::string("测试"));
    CHECK_EQ(rd.data.index.at(42).done_iso.value(), std::string("2026-09-22 04:34:25"));
    CHECK_EQ(rd.data.wave.lanes.at("A").pages, 1);
    CHECK_EQ(rd.data.writer_instance, std::string("abcdefghijk"));
    Json raw = Json::parse(platform::read_text_file(store.path()));
    CHECK(raw.contains("writer") && raw["writer"]["instance_id"] == "abcdefghijk");
    CHECK(raw["index"].is_array() && raw["history"].is_array());

    // F3: .bak 只保留“写前上一版”，不被写后的当前版本覆盖。
    CHECK(store.write(data, 201.0, "abcdefghijk"));
    CHECK_EQ(data.revision, 2LL);
    CHECK(std::filesystem::exists(store.backup_path()));
    Json bak_raw = Json::parse(platform::read_text_file(store.backup_path()));
    CHECK_EQ(static_cast<long long>(bak_raw["revision"].get<long long>()), 1LL);
    Json main_raw = Json::parse(platform::read_text_file(store.path()));
    CHECK_EQ(static_cast<long long>(main_raw["revision"].get<long long>()), 2LL);

    // 乐观并发（F6）：用旧基线写回被拒绝，磁盘文件不变。
    const std::string main_before_stale = platform::read_text_file(store.path());
    HrSiteData stale;
    CHECK(!store.write(stale, 202.0));
    CHECK_EQ(platform::read_text_file(store.path()), main_before_stale);
    // 文件锁：锁被占用时写盘失败，释放后可写。
    platform::ensure_directory(store.lock_path());
    HrSiteData concurrent = store.read().data;
    CHECK(!store.write(concurrent, 202.0));
    std::error_code lock_ec;
    std::filesystem::remove(store.lock_path(), lock_ec);
    CHECK(store.write(concurrent, 202.0));
    CHECK_EQ(concurrent.revision, 3LL);

    // F18: 陈旧锁（owner.json 超时）回收成功；未过期的锁拒绝并给出持有者诊断。
    {
        TempDir ltmp("lock");
        HrSiteStore lstore(ltmp.path.string(), "locksite");
        HrSiteData ld;
        CHECK(lstore.write(ld, 100.0));
        CHECK_EQ(ld.revision, 1LL);
        platform::ensure_directory(lstore.lock_path());
        {
            std::ofstream f((lstore.lock_path() / "owner.json").string());
            f << "{\"pid\":999999,\"instance\":\"dead-worker\",\"ts\":1.0}";
        }
        HrSiteData recovered_lock = lstore.read().data;
        CHECK(lstore.write(recovered_lock, 10000.0));  // 10000-1 > kHrLockStaleSeconds
        CHECK_EQ(recovered_lock.revision, 2LL);
        CHECK(!std::filesystem::exists(lstore.lock_path()));
        CHECK(lstore.last_error().empty());

        platform::ensure_directory(lstore.lock_path());
        {
            std::ofstream f((lstore.lock_path() / "owner.json").string());
            f << "{\"pid\":1234,\"instance\":\"holder\",\"ts\":10000.0}";
        }
        HrSiteData blocked = lstore.read().data;
        CHECK(!lstore.write(blocked, 10100.0));  // 100s < 陈旧阈值：仍在持锁
        CHECK(lstore.last_error().find("取不到站点锁") != std::string::npos);
        CHECK(lstore.last_error().find("pid=1234") != std::string::npos);
        CHECK(lstore.last_error().find("holder") != std::string::npos);
        CHECK(std::filesystem::exists(lstore.lock_path()));
        CHECK_EQ(lstore.read().data.revision, 2LL);
        std::error_code rec_ec;
        std::filesystem::remove_all(lstore.lock_path(), rec_ec);
    }

    // corrupt main file falls back to previous-version .bak and reports diagnostic
    std::ofstream(store.path().string()) << "{not json";
    HrReadResult recovered = store.read();
    CHECK(recovered.found && recovered.corrupt);
    CHECK_EQ(recovered.data.index.at(42).name, std::string("测试"));
    CHECK_EQ(recovered.data.revision, 2LL);
    CHECK(!recovered.error.empty());
    // 从 .bak 恢复后写回：覆盖损坏主文件，但不覆盖唯一可用的 .bak。
    const std::string bak_before_recover_write = platform::read_text_file(store.backup_path());
    HrSiteData recovered_data = recovered.data;
    CHECK(store.write(recovered_data, 203.0));
    CHECK_EQ(platform::read_text_file(store.backup_path()), bak_before_recover_write);
    HrReadResult after_recover = store.read();
    CHECK(after_recover.found && !after_recover.corrupt);
    CHECK_EQ(after_recover.data.revision, 3LL);

    // F1: 站点 ID 白名单与路径越界拒绝。
    CHECK(valid_hr_site_id("btschool"));
    CHECK(valid_hr_site_id("site_1-ok"));
    CHECK(!valid_hr_site_id(""));
    CHECK(!valid_hr_site_id("../evil"));
    CHECK(!valid_hr_site_id("a/b"));
    CHECK(!valid_hr_site_id("a\\b"));
    CHECK(!valid_hr_site_id(".."));
    CHECK(!valid_hr_site_id("bad.name"));
    CHECK(!valid_hr_site_id(std::string(65, 'a')));
    for (const std::string bad_site : {"../evil", "a/b", "..", ""}) {
        HrSiteStore bad_store(tmp.path.string(), bad_site);
        CHECK(bad_store.path().empty());
        HrSiteData bad_data;
        CHECK(!bad_store.write(bad_data, 1.0));
        HrReadResult bad_read = bad_store.read();
        CHECK(!bad_read.found && !bad_read.error.empty());
        CHECK(!std::filesystem::exists(tmp.path / "evil.json"));
    }

    // incompatible schema version: read refuses guessing; write refuses overwrite
    TempDir vdir("version");
    HrSiteStore vstore(vdir.path.string(), "site");
    platform::ensure_directory(vstore.dir());
    std::string v1 = R"({"schema_version": 1, "index": []})";
    { std::ofstream f(vstore.path().string()); f << v1; }
    HrReadResult vr = vstore.read();
    CHECK(vr.corrupt);
    CHECK(vr.error.find("schema_version") != std::string::npos);
    CHECK(vr.data.index.empty());
    HrSiteData d2;
    CHECK(!vstore.write(d2, 1.0));
    CHECK_EQ(platform::read_text_file(vstore.path()), v1);

    // HrModule: conservative default disabled + read-only queries zero-write
    TempDir mdir("module");
    auto cfg = std::make_shared<contracts::ConfigView>();
    auto mod = std::make_unique<HrModule>([cfg]() { return cfg; }, mdir.path.string(),
                                          []() { return 500.0; });
    CHECK(!mod->confirm_empty("unknown"));
    CHECK(!mod->refresh({}));
    CHECK(mod->site_status("btschool") == std::nullopt);
    CHECK(mod->site_statuses().empty());
    CHECK(mod->history("btschool", 10).empty());
    CHECK(!std::filesystem::exists(mod->hr_data_dir()));  // queries never create files

    cfg->hr_check.enabled = true;
    contracts::HrSiteCheckConfigView sc;
    sc.enabled = true;
    sc.listing = "list";
    sc.refresh_interval = 43200;
    sc.idle_refresh_interval = 86400;
    cfg->hr_check.sites["btschool"] = sc;
    HrModule mod2([cfg]() { return cfg; }, mdir.path.string(), []() { return 600.0; });
    auto s0 = mod2.site_status("btschool");
    CHECK(s0.has_value() && s0->enabled && s0->blocking_reason == "no-wave");
    CHECK(!std::filesystem::exists(mod2.hr_data_dir()));

    CHECK(mod2.refresh({"btschool"}));
    CHECK(mod2.force_requested("btschool"));
    CHECK_EQ(mod2.pending_refresh_count(), static_cast<std::size_t>(1));
    CHECK(!std::filesystem::exists(mod2.hr_data_dir()));  // refresh only sets force flag
    CHECK(!mod2.refresh({"missing"}));

    CHECK(mod2.confirm_empty("btschool"));
    CHECK(std::filesystem::exists(mod2.hr_data_dir() / "btschool.json"));
    std::string after_first = platform::read_text_file(mod2.hr_data_dir() / "btschool.json");
    CHECK(mod2.confirm_empty("btschool"));  // idempotent
    std::string after_second = platform::read_text_file(mod2.hr_data_dir() / "btschool.json");
    CHECK_EQ(after_first, after_second);
    auto hist = mod2.history("btschool", 10);
    CHECK_EQ(hist.size(), static_cast<std::size_t>(1));
    CHECK_EQ(hist[0].kind, std::string("confirm_empty"));
    auto s1 = mod2.site_status("btschool");
    CHECK(std::fabs(s1->empty_confirmed_at - 600.0) < 1e-9);
    CHECK_EQ(s1->blocking_reason, std::string("no-wave"));

    // F12: 主文件损坏但备份可读 / 无备份损坏 / 更高优先阻断不覆盖。
    auto add_site = [&](const std::string& name, bool enabled) {
        contracts::HrSiteCheckConfigView scv;
        scv.enabled = enabled;
        scv.listing = name;
        cfg->hr_check.sites[name] = scv;
    };
    add_site("sitegood", true);
    add_site("sitebad", true);
    add_site("siteprio", true);
    auto seed_site = [&](const std::string& name, double retry_after) {
        HrSiteStore s(mdir.path.string(), name);
        HrSiteData d;
        d.wave.wave_ts = 100.0;
        d.retry_after_until = retry_after;
        CHECK(s.write(d, 10.0));
        CHECK(s.write(d, 11.0));
    };
    seed_site("sitegood", 0.0);
    seed_site("sitebad", 0.0);
    seed_site("siteprio", 9999.0);
    { std::ofstream f((mdir.path / "hr" / "sitegood.json").string()); f << "{broken"; }
    { std::ofstream f((mdir.path / "hr" / "sitebad.json").string()); f << "{broken"; }
    std::filesystem::remove(mdir.path / "hr" / "sitebad.json.bak");
    { std::ofstream f((mdir.path / "hr" / "siteprio.json").string()); f << "{broken"; }

    auto vg = mod2.site_status("sitegood");
    CHECK(vg.has_value());
    CHECK_EQ(vg->blocking_reason, std::string("corrupt-file"));
    CHECK(vg->diagnostic.find("JSON") != std::string::npos || !vg->diagnostic.empty());
    CHECK_EQ(vg->wave_ts, 100.0);  // 备份可读：状态来自 .bak
    auto vb = mod2.site_status("sitebad");
    CHECK(vb.has_value());
    CHECK_EQ(vb->blocking_reason, std::string("corrupt-file"));  // 无备份损坏不被派生的 no-wave 掩盖
    CHECK(!vb->diagnostic.empty());
    auto vp = mod2.site_status("siteprio");
    CHECK(vp.has_value());
    CHECK_EQ(vp->blocking_reason, std::string("retry-after"));  // 更优先阻断不被覆盖
    CHECK(!vp->diagnostic.empty());
    bool saw_good = false, saw_bad = false, saw_prio = false;
    for (const auto& v : mod2.site_statuses()) {
        if (v.site == "sitegood") { saw_good = v.blocking_reason == "corrupt-file" && !v.diagnostic.empty(); }
        if (v.site == "sitebad") { saw_bad = v.blocking_reason == "corrupt-file" && !v.diagnostic.empty(); }
        if (v.site == "siteprio") { saw_prio = v.blocking_reason == "retry-after" && !v.diagnostic.empty(); }
    }
    CHECK(saw_good && saw_bad && saw_prio);
    for (const auto& name : {"sitegood", "sitebad", "siteprio"}) cfg->hr_check.sites.erase(name);

    // F11: refresh({}) 展开全部启用站点，禁用站点不标记；无启用站点返回 false。
    {
        TempDir rdir("refresh");
        auto rcfg = std::make_shared<contracts::ConfigView>();
        rcfg->hr_check.enabled = true;
        contracts::HrSiteCheckConfigView ea, eb, ec;
        ea.enabled = true;
        eb.enabled = true;
        ec.enabled = false;
        rcfg->hr_check.sites["sitea"] = ea;
        rcfg->hr_check.sites["siteb"] = eb;
        rcfg->hr_check.sites["sitec"] = ec;
        HrModule rmod([rcfg]() { return rcfg; }, rdir.path.string(), []() { return 800.0; });
        CHECK(rmod.refresh({}));
        CHECK(rmod.force_requested("sitea"));
        CHECK(rmod.force_requested("siteb"));
        CHECK(!rmod.force_requested("sitec"));
        CHECK_EQ(rmod.pending_refresh_count(), static_cast<std::size_t>(2));
        CHECK(!rmod.refresh({"sitea", "sitec"}));  // 显式含禁用站点：部分接受，禁用不标记
        CHECK(!rmod.force_requested("sitec"));
        rcfg->hr_check.sites["sitea"].enabled = false;
        rcfg->hr_check.sites["siteb"].enabled = false;
        HrModule rmod2([rcfg]() { return rcfg; }, rdir.path.string(), []() { return 800.0; });
        CHECK(!rmod2.refresh({}));
        CHECK_EQ(rmod2.pending_refresh_count(), static_cast<std::size_t>(0));
    }

    cfg->hr_check.enabled = false;
    auto s2 = mod2.site_status("btschool");
    CHECK(s2.has_value() && !s2->enabled && s2->blocking_reason == "disabled");
    CHECK(!mod2.refresh({"btschool"}));

    // shared_dir override
    TempDir shared("shared");
    cfg->hr_check.enabled = true;
    cfg->hr_check.shared_dir = shared.path.string();
    HrModule mod3([cfg]() { return cfg; }, mdir.path.string(), []() { return 700.0; });
    CHECK_EQ(mod3.hr_data_dir(), shared.path / "hr");

    // F18: HrModule 暴露只读退化原因（锁占用→写失败），释放锁后可写且原因清空。
    {
        TempDir rtmp("readonly");
        auto rcfg = std::make_shared<contracts::ConfigView>();
        rcfg->hr_check.enabled = true;
        contracts::HrSiteCheckConfigView rsite;
        rsite.enabled = true;
        rsite.listing = "list";
        rcfg->hr_check.sites["rosite"] = rsite;
        HrModule rmod([rcfg]() { return rcfg; }, rtmp.path.string(), []() { return 9000.0; });
        HrSiteStore rs(rtmp.path.string(), "rosite");
        platform::ensure_directory(rs.lock_path());
        {
            std::ofstream f((rs.lock_path() / "owner.json").string());
            f << "{\"pid\":4321,\"instance\":\"busy\",\"ts\":9000.0}";
        }
        CHECK(!rmod.confirm_empty("rosite"));
        CHECK(rmod.readonly_reason().find("取不到站点锁") != std::string::npos);
        CHECK(rmod.readonly_reason().find("busy") != std::string::npos);
        CHECK(!std::filesystem::exists(rs.path()));
        std::error_code rec_ec;
        std::filesystem::remove_all(rs.lock_path(), rec_ec);
        CHECK(rmod.confirm_empty("rosite"));
        CHECK(rmod.readonly_reason().empty());
        CHECK(std::filesystem::exists(rs.path()));
    }
}

// F1: site_views() 受 HR 全局总开关 hr_check.enabled 闸门: 全局关闭时即使站点残留数据,
// 也不装配视图(全体回退本地判据); 全局开启且站点有数据时才出视图。
void test_site_views_global_gate() {
    TempDir tmp("siteviews");

    // 先落一份站点 fixture(模拟上一会话抓取残留)。
    {
        HrSiteStore seed(tmp.path.string(), "btschool");
        HrSiteData d;
        d.wave.wave_ts = 100.0;
        CHECK(seed.write(d, 10.0));
    }

    auto cfg = std::make_shared<contracts::ConfigView>();
    contracts::TrackerConfigView tracker;
    tracker.name = "btschool";
    tracker.hr_check = contracts::HrSiteCheckConfigView{};
    tracker.hr_check->enabled = true;
    tracker.hr_check->listing = "list";
    cfg->trackers.push_back(std::move(tracker));

    auto make_module = [&]() {
        return std::make_unique<HrModule>([cfg]() { return cfg; }, tmp.path.string(),
                                          []() { return 500.0; });
    };

    // 全局关闭: 视图空, 判定侧拿不到站点证据。
    cfg->hr_check.enabled = false;
    auto views_off = make_module()->site_views();
    CHECK(views_off != nullptr);
    CHECK(views_off->empty());

    // 全局开启: 站点 fixture 存在, 装配出 btschool 视图。
    cfg->hr_check.enabled = true;
    auto views_on = make_module()->site_views();
    CHECK(views_on != nullptr);
    CHECK(views_on->count("btschool") == 1U);
}

// F11: site_views() 两条兜底分支: config_ 回调返回 nullptr → 空 map; 站点文件缺失/损坏
// 时 read() 回空数据, 装配空视图且不抛错(判定侧 NoEvidence 走本地兜底)。
void test_site_views_null_config_and_missing_or_corrupt() {
    TempDir tmp("siteviews2");

    // 分支 A: config_ 回调返回 nullptr。
    HrModule null_cfg([]() -> std::shared_ptr<const contracts::ConfigView> { return nullptr; },
                      tmp.path.string(), []() { return 500.0; });
    auto null_views = null_cfg.site_views();
    CHECK(null_views != nullptr);
    CHECK(null_views->empty());

    auto cfg = std::make_shared<contracts::ConfigView>();
    cfg->hr_check.enabled = true;
    auto add_tracker = [&](const std::string& name) {
        contracts::TrackerConfigView t;
        t.name = name;
        t.hr_check = contracts::HrSiteCheckConfigView{};
        t.hr_check->enabled = true;
        t.hr_check->listing = "list";
        cfg->trackers.push_back(std::move(t));
    };
    add_tracker("ghost");   // 文件从未写过: 缺失
    add_tracker("rotten");  // 落损坏内容

    // 损坏文件: 直接写垃圾 JSON(只读保守回空, 不抛错)。
    HrSiteStore rotten(tmp.path.string(), "rotten");
    platform::ensure_directory(rotten.dir());
    std::ofstream bad(rotten.path().string(), std::ios::binary);
    bad << "{not-valid-json";
    bad.close();

    HrModule mod([cfg]() { return cfg; }, tmp.path.string(), []() { return 500.0; });
    auto views = mod.site_views();  // 缺失/损坏均不抛错
    CHECK(views != nullptr);
    CHECK(views->count("ghost") == 1U);
    CHECK(views->count("rotten") == 1U);
    for (const char* name : {"ghost", "rotten"}) {
        const HrSiteView& v = views->at(name);
        CHECK(v.lane_a.empty());
        CHECK(v.lane_terminal.empty());
    }
}

void test_config_validation() {
    TempDir tmp("config");
    auto write_yaml = [&](const std::string& name, const std::string& text) {
        auto p = tmp.path / name;
        std::ofstream f(p.string());
        f << text;
        return p.string();
    };
    std::string ok = write_yaml("ok.yml",
        "config:\n"
        "  trackers:\n"
        "    btschool:\n"
        "      domains: [pt.btschool.club]\n"
        "      hr:\n"
        "        required_seeding_time: 30s\n"
        "  hr_check:\n"
        "    enabled: true\n"
        "    min_interval: 90\n"
        "    max_requests_per_day: 240\n"
        "    max_pages_per_wave: 30\n"
        "    reuse_window: 7200\n"
        "    allow_window: \"08:00-23:30\"\n"
        "    channel:\n"
        "      enabled: false\n"
        "      name: hr-ext\n"
        "      host: 127.0.0.1\n"
        "      port: 0\n"
        "      discovery_port: 18788\n"
        "      pairing: auto\n"
        "      request_timeout: 180\n"
        "    sites:\n"
        "      btschool:\n"
        "        enabled: true\n"
        "        tracker: btschool\n"
        "        refresh_interval: 43200\n"
        "        idle_refresh_interval: 86400\n");
    auto loaded = auto_qb::config_runtime::load_config_file(ok);
    CHECK(loaded.errors.empty());
    CHECK(loaded.config != nullptr && loaded.config->hr_check.enabled);
    const auto& hrc = loaded.config->hr_check;
    CHECK_EQ(hrc.min_interval, 90.0);
    CHECK_EQ(hrc.max_requests_per_day, 240);
    CHECK_EQ(hrc.max_pages_per_wave, 30);
    CHECK_EQ(hrc.reuse_window, 7200.0);
    CHECK_EQ(hrc.allow_window, std::string("08:00-23:30"));
    CHECK(!hrc.channel.enabled);
    CHECK_EQ(hrc.channel.name, std::string("hr-ext"));
    CHECK_EQ(hrc.channel.host, std::string("127.0.0.1"));
    CHECK_EQ(hrc.channel.port, 0);
    CHECK_EQ(hrc.channel.discovery_port, 18788);
    CHECK_EQ(hrc.channel.pairing, std::string("auto"));
    CHECK_EQ(hrc.channel.request_timeout, 180.0);
    CHECK_EQ(hrc.sites.size(), static_cast<std::size_t>(1));
    const auto& site = hrc.sites.at("btschool");
    CHECK(site.enabled);
    CHECK_EQ(site.tracker, std::string("btschool"));
    CHECK_EQ(site.refresh_interval, 43200.0);
    CHECK_EQ(site.idle_refresh_interval, 86400.0);
    // 页面事实由档案填充到绑定结果视图(派生 tracker.hr_check), 不来自站点条目。
    CHECK(loaded.config->trackers.size() == 1U);
    const auto& bound = loaded.config->trackers[0].hr_check;
    CHECK(bound.has_value());
    CHECK_EQ(bound->adapter, std::string("btschool"));
    CHECK_EQ(bound->hr_page_url, std::string("https://pt.btschool.club/myhr.php"));
    CHECK_EQ(bound->download_path, std::string("/download.php?id={id}"));
    CHECK_EQ(bound->page_param, std::string("page"));
    CHECK_EQ(bound->listing, std::string("list"));
    CHECK_EQ(bound->required_seeding_time, 30.0);
    CHECK(bound->fetchable());

    // F8: 单位字符串映射与显式默认值覆盖。
    std::string mapped = write_yaml("mapped.yml",
        "config:\n"
        "  hr_check:\n"
        "    enforced: false\n"
        "    min_interval: 90s\n"
        "    reuse_window: 2h\n"
        "    channel:\n"
        "      enabled: true\n"
        "      name: custom-ext\n"
        "      host: 10.0.0.5\n"
        "      port: 18800\n"
        "      discovery_port: 19000\n"
        "      pairing: manual\n"
        "      request_timeout: 90s\n"
        "    sites:\n"
        "      carpt:\n"
        "        enabled: true\n"
        "        tracker: carpt\n"
        "        adapter: carpt\n"
        "        hr_page_url: https://car.example/myhr.php\n"
        "        download_path: /download.php?id={id}\n"
        "        page_param: p\n"
        "        refresh_interval: 12h\n"
        "        idle_refresh_interval: 1d\n"
        "        required_seeding_time: 45m\n"
        "        listing: list\n");
    auto mloaded = auto_qb::config_runtime::load_config_file(mapped);
    // 未知键 enforced 仍由现有严格键校验拒绝，但已知字段的合法取值不应产生额外字段错误。
    CHECK(std::any_of(mloaded.errors.begin(), mloaded.errors.end(),
                      [](const std::string& e) { return e.find("enforced") != std::string::npos; }));
    std::string mapped_ok = write_yaml("mapped_ok.yml",
        "config:\n"
        "  trackers:\n"
        "    carpt:\n"
        "      domains: [tracker.carpt.net]\n"
        "      hr:\n"
        "        required_seeding_time: 45m\n"
        "  hr_check:\n"
        "    min_interval: 90s\n"
        "    reuse_window: 2h\n"
        "    channel:\n"
        "      enabled: true\n"
        "      name: custom-ext\n"
        "      host: 10.0.0.5\n"
        "      port: 18800\n"
        "      discovery_port: 19000\n"
        "      pairing: manual\n"
        "      request_timeout: 90s\n"
        "    sites:\n"
        "      carpt:\n"
        "        enabled: true\n"
        "        tracker: carpt\n"
        "        refresh_interval: 12h\n"
        "        idle_refresh_interval: 1d\n");
    auto mok = auto_qb::config_runtime::load_config_file(mapped_ok);
    CHECK(mok.errors.empty());
    CHECK(mok.config != nullptr);
    const auto& m = mok.config->hr_check;
    CHECK_EQ(m.min_interval, 90.0);
    CHECK_EQ(m.reuse_window, 7200.0);
    CHECK_EQ(m.max_requests_per_day, 240);  // 未写时保留默认
    CHECK(m.channel.enabled);
    CHECK_EQ(m.channel.name, std::string("custom-ext"));
    CHECK_EQ(m.channel.host, std::string("10.0.0.5"));
    CHECK_EQ(m.channel.port, 18800);
    CHECK_EQ(m.channel.discovery_port, 19000);
    CHECK_EQ(m.channel.pairing, std::string("manual"));
    CHECK_EQ(m.channel.request_timeout, 90.0);
    const auto& ms = m.sites.at("carpt");
    CHECK_EQ(ms.refresh_interval, 43200.0);
    CHECK_EQ(ms.idle_refresh_interval, 86400.0);
    CHECK(mok.config->trackers.size() == 1U);
    const auto& mbound = mok.config->trackers[0].hr_check;
    CHECK(mbound.has_value());
    CHECK_EQ(mbound->required_seeding_time, 2700.0);
    CHECK_EQ(mbound->page_param, std::string("page"));

    std::string bad_window = write_yaml("bad_window.yml",
        "config:\n  hr_check:\n    allow_window: \"25:00-26:00\"\n");
    CHECK(!auto_qb::config_runtime::load_config_file(bad_window).errors.empty());

    std::string bad_idle = write_yaml("bad_idle.yml",
        "config:\n  hr_check:\n    sites:\n      s:\n        refresh_interval: 100\n        idle_refresh_interval: 50\n");
    CHECK(!auto_qb::config_runtime::load_config_file(bad_idle).errors.empty());

    std::string bad_types = write_yaml("bad_types.yml",
        "config:\n  hr_check:\n    enabled: maybe\n    max_pages_per_wave: 0\n    sites: []\n");
    auto bt = auto_qb::config_runtime::load_config_file(bad_types);
    CHECK(bt.errors.size() >= 2);

    std::string unknown = write_yaml("unknown.yml",
        "config:\n  hr_check:\n    bogus_key: 1\n");
    CHECK(!auto_qb::config_runtime::load_config_file(unknown).errors.empty());

    // F1: 站点 ID 白名单在配置校验阶段拒绝路径分隔符/点/盘符类 ID，且不映射到运行配置。
    std::string bad_site_id = write_yaml("bad_site_id.yml",
        "config:\n  hr_check:\n    sites:\n      \"../evil\":\n        enabled: true\n        listing: list\n"
        "      \"a/b\":\n        enabled: true\n        listing: list\n"
        "      good_site-1:\n        enabled: true\n        listing: list\n");
    auto bsi = auto_qb::config_runtime::load_config_file(bad_site_id);
    CHECK(bsi.errors.size() >= 2);
    CHECK(std::any_of(bsi.errors.begin(), bsi.errors.end(),
                      [](const std::string& e) { return e.find("站点 ID 非法") != std::string::npos; }));
    CHECK(bsi.config == nullptr);  // 配置校验失败不产出运行配置
    std::string good_site_id = write_yaml("good_site_id.yml",
        "config:\n  trackers:\n    bt:\n      domains: [pt.btschool.club]\n      hr:\n        required_seeding_time: 3D\n"
        "  hr_check:\n    sites:\n"
        "      btschool:\n        enabled: true\n");
    auto gsi = auto_qb::config_runtime::load_config_file(good_site_id);
    CHECK(gsi.errors.empty());
    CHECK(gsi.config != nullptr);
    CHECK(gsi.config->hr_check.sites.count("btschool") == 1);
}

void test_wave_state_machine() {
    HrAdapterConfig conf;
    conf.site = "btschool";
    conf.hr_page_url = "https://pt.example/myhr.php";
    conf.download_path = "/download.php?id={id}";
    BtschoolAdapter adapter(conf);

    auto base_url = [&](const std::string& lane, int page = 1) { return adapter.page_url(lane, page); };
    auto ok_resp = [](const std::string& text) {
        HrFetchResponse r;
        r.ok = true;
        r.status = 200;
        r.text = text;
        return r;
    };

    // Full successful wave: A two pages with descending done time, B/C one page.
    {
        FakeFetcher fetcher;
        fetcher.pages[base_url("A", 1)] = ok_resp(make_page({{101, "2026-09-22 04:00:00"}, {102, "2026-09-21 04:00:00"}}, true));
        fetcher.pages[base_url("A", 2)] = ok_resp(make_page({{103, "2026-09-20 04:00:00"}}, false));
        fetcher.pages[base_url("B", 1)] = ok_resp(make_page({{201, "2026-09-22 03:00:00"}}, false));
        fetcher.pages[base_url("C", 1)] = ok_resp(make_page({{301, "2026-09-22 02:00:00"}}, false));
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 1000.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"}, false);
        CHECK_EQ(res.action, std::string("refreshed"));
        CHECK_EQ(res.reason_kind, std::string(""));
        CHECK_EQ(res.pages_fetched, 4);
        CHECK_EQ(res.entries, 5);
        CHECK_EQ(fetcher.calls.size(), static_cast<std::size_t>(4));
        CHECK(data.wave.lanes.at("A").ok() && data.wave.lanes.at("A").pages == 2 && data.wave.lanes.at("A").rows == 3);
        CHECK(data.wave.lanes.at("A").full_depth);
        CHECK(data.wave.lanes.at("B").full_depth && data.wave.lanes.at("C").full_depth);
        CHECK(data.wave.releases_enabled);
        CHECK(!data.wave.zero_rows);
        CHECK(data.wave.healthy_ts == 1000.0);
        CHECK(data.expires_at == 1000.0 + 7200.0);
        CHECK_EQ(data.history.size(), static_cast<std::size_t>(1));
        CHECK_EQ(data.history[0].kind, std::string("wave"));
        CHECK_EQ(data.history[0].trigger, std::string("auto"));
        CHECK_EQ(data.index.at(101).first_seen, 1000.0);
        CHECK_EQ(data.index.at(101).last_seen, 1000.0);
        CHECK(data.wave.prev_a_tids.count(101) == 1);

        // Idempotent re-run of the same pages: no duplicate tids/history append, first_seen preserved.
        HrWaveResult res2 = runner.run_wave(data, {"A", "B", "C"}, true);
        CHECK_EQ(res2.entries, 5);
        CHECK_EQ(data.index.size(), static_cast<std::size_t>(5));
        CHECK_EQ(data.history.size(), static_cast<std::size_t>(2));
        CHECK_EQ(data.history[1].trigger, std::string("manual"));
    }

    // max_pages_per_wave truncation (budget): only A page 1 fetched, B/C never reached.
    {
        FakeFetcher fetcher;
        fetcher.pages[base_url("A", 1)] = ok_resp(make_page({{101, "2026-09-22 04:00:00"}}, true));
        fetcher.pages[base_url("B", 1)] = ok_resp(make_page({{201, "2026-09-21 04:00:00"}}, false));
        fetcher.pages[base_url("C", 1)] = ok_resp(make_page({{301, "2026-09-20 04:00:00"}}, false));
        HrWaveConfig wc;
        wc.max_pages_per_wave = 1;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 2000.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"}, false);
        CHECK_EQ(res.action, std::string("partial"));
        CHECK_EQ(res.reason_kind, std::string("budget"));
        CHECK_EQ(res.pages_fetched, 1);
        CHECK_EQ(fetcher.calls.size(), static_cast<std::size_t>(1));
        CHECK_EQ(data.wave.lanes.at("A").status, std::string("ok"));
        CHECK(data.wave.lanes.at("A").detail.find("上限") != std::string::npos);
        CHECK_EQ(data.wave.lanes.at("B").status, std::string("failed"));
        CHECK(data.wave.lanes.at("B").detail.find("预算") != std::string::npos);
        CHECK_EQ(data.wave.lanes.at("C").status, std::string("failed"));
        CHECK(!data.wave.releases_enabled);
        CHECK(data.wave.notes.find("上限") != std::string::npos);
    }

    // Header missing → structural abort, all lanes failed → error, parse reason.
    {
        FakeFetcher fetcher;
        for (const auto& lane : {"A", "B", "C"}) fetcher.pages[base_url(lane, 1)] = ok_resp("<html><body>revised</body></html>");
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 3000.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(res.action, std::string("error"));
        CHECK(res.parse_problem);
        CHECK_EQ(data.wave.lanes.at("A").status, std::string("failed"));
        CHECK(data.wave.lanes.at("A").detail.find("未找到 HR 表") != std::string::npos);
        CHECK_EQ(data.wave.lanes.at("A").fail_streak, 1);
        CHECK(!data.wave.releases_enabled);
    }

    // Order violation → forced early stop, previous pages retain data, parse_problem + partial.
    {
        FakeFetcher fetcher;
        fetcher.pages[base_url("A", 1)] = ok_resp(make_page({{101, "2026-09-22 04:00:00"}}, true));
        fetcher.pages[base_url("A", 2)] = ok_resp(make_page(
            {{102, "2026-09-21 04:00:00"}, {103, "2026-09-19 04:00:00"}, {104, "2026-09-20 04:00:00"}}, false));
        fetcher.pages[base_url("B", 1)] = ok_resp(make_page({{201, "2026-09-22 03:00:00"}}, false));
        fetcher.pages[base_url("C", 1)] = ok_resp(make_page({{301, "2026-09-22 02:00:00"}}, false));
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 4000.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(res.action, std::string("partial"));
        CHECK_EQ(res.reason_kind, std::string("parse"));
        CHECK(res.parse_problem);
        CHECK_EQ(data.wave.lanes.at("A").pages, 1);
        CHECK_EQ(data.wave.lanes.at("A").rows, 1);
        CHECK(data.wave.lanes.at("A").status == "ok");
        CHECK(data.wave.lanes.at("A").detail.find("排序违反") != std::string::npos);
        CHECK(!data.wave.lanes.at("A").full_depth);
        CHECK(data.index.count(101) == 1 && data.index.count(102) == 0);
        CHECK(data.wave.lanes.at("B").ok() && data.wave.lanes.at("C").ok());
    }

    // Page-level fetch failure: lane truncated, other lanes continue; fail streak increments for failed lane.
    {
        FakeFetcher fetcher;
        fetcher.pages[base_url("A", 1)].ok = false;
        fetcher.pages[base_url("A", 1)].error = "timeout";
        fetcher.pages[base_url("B", 1)] = ok_resp(make_page({{201, "2026-09-22 03:00:00"}}, false));
        fetcher.pages[base_url("C", 1)] = ok_resp(make_page({{301, "2026-09-22 02:00:00"}}, false));
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 4500.0; });
        HrSiteData data;
        data.wave.lanes["A"].fail_streak = 2;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(res.action, std::string("partial"));
        CHECK(res.had_error);
        CHECK_EQ(data.wave.lanes.at("A").status, std::string("failed"));
        CHECK_EQ(data.wave.lanes.at("A").fail_streak, 3);
        CHECK(res.alerted);
        CHECK(data.wave.lanes.at("B").ok() && data.wave.lanes.at("C").ok());
    }

    // Zero rows: full depth but unconfirmed empty blocks releases; confirm_empty then re-run allows releases.
    {
        FakeFetcher fetcher;
        for (const auto& lane : {"A", "B", "C"}) fetcher.pages[base_url(lane, 1)] = ok_resp(make_page({}, false));
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 5000.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(res.action, std::string("refreshed"));
        CHECK(data.wave.zero_rows);
        CHECK(!data.wave.releases_enabled);
        CHECK(data.wave.notes.find("未人工确认空集") != std::string::npos);
        data.empty_confirmed_at = 4999.0;
        HrWaveResult res2 = runner.run_wave(data, {"A", "B", "C"});
        CHECK(data.wave.zero_rows);
        CHECK(data.wave.releases_enabled);
        CHECK_EQ(res2.action, std::string("refreshed"));
    }

    // Counters claim mismatch in a full-depth lane freezes releases; claims all zero confirm empty.
    {
        HrAdapterConfig c2 = conf;
        c2.site = "btschool";
        BtschoolAdapter adapt(c2);
        FakeFetcher fetcher;
        auto page_with_bar = [](int claimed, const std::string& rows) {
            return "<font class=\"color_bonus\">&nbsp;H&amp;R:</font><a href=\"myhr.php\">" +
                   std::to_string(claimed) + "/0</a>" + rows;
        };
        fetcher.pages[base_url("A", 1)] = ok_resp(page_with_bar(2, make_page({{101, "2026-09-22 04:00:00"}}, false)));
        fetcher.pages[base_url("B", 1)] = ok_resp(page_with_bar(0, make_page({}, false)));
        fetcher.pages[base_url("C", 1)] = ok_resp(page_with_bar(0, make_page({}, false)));
        HrWaveConfig wc;
        HrWaveRunner runner(adapt, fetcher, wc, []() { return 6000.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(data.wave.lanes.at("A").count_claim.value(), 2);
        CHECK(!data.wave.lanes.at("A").count_match.value());
        CHECK_EQ(data.wave.lanes.at("A").count_mismatch_streak, 1);
        CHECK(!data.wave.releases_enabled);
        CHECK(data.wave.notes.find("对不平") != std::string::npos);
        (void)res;
    }

    // Retry-After aborts whole wave as waiting, sets retry_after_until.
    {
        FakeFetcher fetcher;
        HrFetchResponse ra;
        ra.ok = false;
        ra.retry_after = 3600.0;
        fetcher.pages[base_url("A", 1)] = ra;
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 7000.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(res.action, std::string("waiting"));
        CHECK_EQ(data.retry_after_until, 7000.0 + 3600.0);
        CHECK_EQ(data.wave.lanes.at("A").status, std::string("failed"));
        CHECK_EQ(data.wave.lanes.at("B").status, std::string("failed"));
        CHECK_EQ(data.wave.lanes.at("C").status, std::string("failed"));
    }

    // F9: channel_unavailable（部分档已取数）→ 波级截断，已抓取行保留；stopped → 全档失败 error。
    {
        FakeFetcher fetcher;
        fetcher.pages[base_url("A", 1)] = ok_resp(make_page({{101, "2026-09-22 04:00:00"}}, true));
        HrFetchResponse down;
        down.ok = false;
        down.channel_unavailable = true;
        down.error = "channel down";
        fetcher.pages[base_url("B", 1)] = down;
        fetcher.pages[base_url("C", 1)] = ok_resp(make_page({{301, "2026-09-22 02:00:00"}}, false));
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 8000.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(res.action, std::string("partial"));
        CHECK(res.had_error);
        CHECK(!res.parse_problem);
        CHECK_EQ(res.reason_kind, std::string("parse"));
        CHECK_EQ(res.pages_fetched, 1);
        CHECK_EQ(data.wave.lanes.at("A").status, std::string("ok"));
        CHECK_EQ(data.wave.lanes.at("A").pages, 1);
        CHECK_EQ(data.wave.lanes.at("A").rows, 1);
        CHECK(!data.wave.lanes.at("A").full_depth);
        CHECK(data.wave.lanes.at("A").detail.find("失效点之前数据有效") != std::string::npos);
        CHECK_EQ(data.wave.lanes.at("A").fail_streak, 0);
        CHECK_EQ(data.wave.lanes.at("A").rows, 1);
        CHECK_EQ(data.wave.lanes.at("B").status, std::string("failed"));
        CHECK_EQ(data.wave.lanes.at("B").fail_streak, 1);
        CHECK_EQ(data.wave.lanes.at("B").detail, std::string("channel down"));
        CHECK_EQ(data.wave.lanes.at("C").status, std::string("failed"));
        CHECK_EQ(data.wave.lanes.at("C").fail_streak, 1);
        CHECK(data.index.count(101) == 1);  // 已合并行保留
        CHECK(data.wave.notes.find("波级取数失败: channel down") != std::string::npos);
    }
    {
        FakeFetcher fetcher;
        HrFetchResponse stopped;
        stopped.ok = false;
        stopped.stopped = true;
        stopped.error = "stopped by operator";
        fetcher.pages[base_url("A", 1)] = stopped;
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 8100.0; });
        HrSiteData data;
        HrEntry old;
        old.tid = 901;
        old.name = "旧行";
        old.lane = "A";
        old.active = true;
        data.index[901] = old;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(res.action, std::string("error"));
        CHECK(res.had_error);
        CHECK_EQ(res.reason_kind, std::string(""));
        for (const auto& lane : {"A", "B", "C"}) {
            CHECK_EQ(data.wave.lanes.at(lane).status, std::string("failed"));
            CHECK_EQ(data.wave.lanes.at(lane).fail_streak, 1);
            CHECK_EQ(data.wave.lanes.at(lane).detail, std::string("stopped by operator"));
        }
        CHECK(data.index.count(901) == 1 && data.index.at(901).active);
        CHECK(data.wave.notes.find("波级取数失败: stopped by operator") != std::string::npos);
    }

    // F10: 登录页 / 挑战页 / 高缺失率 HTML 的三类解析/会话中止路径。
    {
        FakeFetcher fetcher;
        fetcher.pages[base_url("A", 1)] = ok_resp(make_page({{101, "2026-09-22 04:00:00"}}, true));
        fetcher.pages[base_url("A", 2)] =
            ok_resp("<html><body><form action=\"takelogin.php\"><input name=\"password\"></form></body></html>");
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 8200.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A"});
        CHECK_EQ(res.action, std::string("partial"));
        CHECK(res.had_error);
        CHECK(!res.parse_problem);
        CHECK_EQ(res.reason_kind, std::string("parse"));
        CHECK_EQ(data.wave.lanes.at("A").status, std::string("ok"));
        CHECK_EQ(data.wave.lanes.at("A").pages, 1);
        CHECK_EQ(data.wave.lanes.at("A").rows, 1);
        CHECK(!data.wave.lanes.at("A").full_depth);
        CHECK(data.wave.lanes.at("A").detail.find("登录已失效") != std::string::npos);
        CHECK(data.index.count(101) == 1);
        CHECK(data.wave.notes.find("命中登录页") != std::string::npos);
    }
    {
        FakeFetcher fetcher;
        const std::string login_html =
            "<html><body><form action=\"takelogin.php\"><input name=\"password\"></form></body></html>";
        for (const auto& lane : {"A", "B", "C"}) fetcher.pages[base_url(lane, 1)] = ok_resp(login_html);
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 8250.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(res.action, std::string("error"));
        CHECK(res.had_error);
        CHECK(!res.parse_problem);
        CHECK_EQ(res.reason_kind, std::string(""));
        for (const auto& lane : {"A", "B", "C"}) {
            CHECK_EQ(data.wave.lanes.at(lane).status, std::string("failed"));
            CHECK_EQ(data.wave.lanes.at(lane).detail, std::string("登录已失效"));
            CHECK_EQ(data.wave.lanes.at(lane).fail_streak, 1);
        }
        CHECK(data.index.empty());
    }
    {
        FakeFetcher fetcher;
        fetcher.pages[base_url("A", 1)] = ok_resp(make_page({{101, "2026-09-22 04:00:00"}}, true));
        fetcher.pages[base_url("A", 2)] = ok_resp("<html><body>Just a moment... checking your browser</body></html>");
        fetcher.pages[base_url("B", 1)] = ok_resp(make_page({}, false));
        fetcher.pages[base_url("C", 1)] = ok_resp(make_page({}, false));
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 8300.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(res.action, std::string("partial"));
        CHECK(res.had_error);
        CHECK(!res.parse_problem);
        CHECK_EQ(res.reason_kind, std::string("parse"));
        CHECK_EQ(data.wave.lanes.at("A").status, std::string("ok"));
        CHECK_EQ(data.wave.lanes.at("A").pages, 1);
        CHECK_EQ(data.wave.lanes.at("A").rows, 1);
        CHECK(!data.wave.lanes.at("A").full_depth);
        CHECK(data.wave.lanes.at("A").detail.find("命中挑战页") != std::string::npos);
        CHECK(data.wave.lanes.at("B").ok() && data.wave.lanes.at("C").ok());
        CHECK(data.index.count(101) == 1);
    }
    {
        std::string html =
            "<html><body><table><tr><td class=\"embedded\"><table><tr>"
            "<td>HR编号</td><td>种子名称</td><td>上传量</td><td>下载量</td><td>分享率</td>"
            "<td>还需做种时间</td><td>完成时间</td><td>剩余达标时间</td><td>20000魔力值免罪</td></tr>";
        html += make_row(199, "", "2026-09-22 04:00:00");
        html += "</table></td></tr></table><font><b>下一页</b></font></body></html>";
        FakeFetcher fetcher;
        fetcher.pages[base_url("A", 1)] = ok_resp(html);
        fetcher.pages[base_url("B", 1)] = ok_resp(make_page({}, false));
        fetcher.pages[base_url("C", 1)] = ok_resp(make_page({}, false));
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 8400.0; });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(res.action, std::string("partial"));
        CHECK(res.parse_problem);
        CHECK(!res.had_error);
        CHECK_EQ(res.reason_kind, std::string("parse"));
        CHECK_EQ(data.wave.lanes.at("A").status, std::string("failed"));
        CHECK_EQ(data.wave.lanes.at("A").pages, 0);
        CHECK_EQ(data.wave.lanes.at("A").fail_streak, 1);
        CHECK(data.wave.lanes.at("A").detail.find("必填字段缺失率 100%") != std::string::npos);
        CHECK_EQ(data.wave.lanes.at("B").status, std::string("ok"));
        CHECK_EQ(data.wave.lanes.at("C").status, std::string("ok"));
        CHECK(data.index.count(199) == 0);
    }

    // F4: 波末 prev_a_tids 取自本波 seen 集合，而非 last_seen == wave now。
    {
        FakeFetcher fetcher;
        fetcher.pages[base_url("A", 1)] = ok_resp(make_page({{101, "2026-09-22 04:00:00"}}, false));
        fetcher.pages[base_url("B", 1)] = ok_resp(make_page({}, false));
        fetcher.pages[base_url("C", 1)] = ok_resp(make_page({}, false));
        HrWaveConfig wc;
        int clock_calls = 0;
        HrWaveRunner runner(adapter, fetcher, wc, [&]() {
            ++clock_calls;
            return clock_calls <= 5 ? 9000.0 : 9500.0;  // 行合并时 9000，波末 now 已到 9500
        });
        HrSiteData data;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C"});
        CHECK_EQ(data.index.at(101).last_seen, 9000.0);
        CHECK_EQ(res.wave.wave_ts, 9500.0);
        CHECK_EQ(data.wave.prev_a_tids.size(), static_cast<std::size_t>(1));
        CHECK(data.wave.prev_a_tids.count(101) == 1);
    }

    // F5: A 档观察期（位置覆盖时推进、2 波出口写 verified）；终态冻结；换 tid 接管清旧 active。
    {
        FakeFetcher fetcher1;
        fetcher1.pages[base_url("A", 1)] = ok_resp(make_page({{501, "2026-09-20 00:00:00"}}, false));
        fetcher1.pages[base_url("B", 1)] = ok_resp(make_page({}, false));
        fetcher1.pages[base_url("C", 1)] = ok_resp(make_page({}, false));
        HrWaveConfig wc;
        HrWaveRunner r1(adapter, fetcher1, wc, []() { return 10000.0; });
        HrSiteData data;
        HrEntry seed;
        seed.tid = 501;
        seed.infohash_v1 = "hash501";
        data.index[501] = seed;
        r1.run_wave(data, {"A", "B", "C"});
        CHECK(data.index.at(501).active);
        CHECK_EQ(data.index.at(501).lane, std::string("A"));
        CHECK(data.wave.prev_a_tids.count(501) == 1);

        FakeFetcher empty_fetcher;
        for (const auto& lane : {"A", "B", "C"}) empty_fetcher.pages[base_url(lane, 1)] = ok_resp(make_page({}, false));
        auto run_empty = [&](double ts) {
            HrWaveRunner r(adapter, empty_fetcher, wc, [ts]() { return ts; });
            return r.run_wave(data, {"A", "B", "C"});
        };
        HrWaveResult w2 = run_empty(10100.0);
        CHECK(data.index.at(501).active);
        CHECK_EQ(data.index.at(501).missing_streak, 1);
        CHECK_EQ(w2.releases_signed, 0);
        CHECK(data.verified.empty());

        // 位置未被覆盖（A 未翻完且无 cutoff）：streak 冻结。
        FakeFetcher fetcher_uncovered;
        fetcher_uncovered.pages[base_url("A", 1)] = ok_resp(make_page({}, true));
        fetcher_uncovered.pages[base_url("A", 2)].ok = false;
        fetcher_uncovered.pages[base_url("B", 1)] = ok_resp(make_page({}, false));
        fetcher_uncovered.pages[base_url("C", 1)] = ok_resp(make_page({}, false));
        HrWaveRunner r_unc(adapter, fetcher_uncovered, wc, []() { return 10200.0; });
        r_unc.run_wave(data, {"A", "B", "C"});
        CHECK(data.index.at(501).active);
        CHECK_EQ(data.index.at(501).missing_streak, 1);

        HrWaveResult w3 = run_empty(10300.0);
        CHECK(!data.index.at(501).active);
        CHECK_EQ(data.index.at(501).missing_streak, 0);
        CHECK_EQ(w3.releases_signed, 1);
        CHECK_EQ(w3.verified_count, 1);
        CHECK_EQ(data.verified.at("hash501").source, std::string("not-listed"));
        CHECK_EQ(data.verified.at("hash501").tid, 501);
        CHECK_EQ(data.verified.at("hash501").verified_ts, 10300.0);
        CHECK(data.wave.notes.find("失踪观察期出口") != std::string::npos);
    }
    {
        FakeFetcher fetcher;
        fetcher.pages[base_url("A", 1)] = ok_resp(make_page({}, false));
        fetcher.pages[base_url("B", 1)] = ok_resp(make_page({}, false));
        fetcher.pages[base_url("C", 1)] = ok_resp(make_page({}, false));
        fetcher.pages[base_url("D", 1)] = ok_resp(make_page({}, false));
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 11000.0; });
        HrSiteData data;
        HrEntry b;
        b.tid = 601;
        b.lane = "B";
        b.active = true;
        b.done_iso = "2026-09-20 00:00:00";
        b.infohash_v1 = "hashB";
        HrEntry c;
        c.tid = 602;
        c.lane = "C";
        c.active = true;
        c.done_iso = "2026-09-20 00:00:00";
        c.infohash_v1 = "hashC";
        HrEntry d;
        d.tid = 603;
        d.lane = "D";
        d.active = true;
        d.done_iso = "2026-09-20 00:00:00";
        d.infohash_v1 = "hashD";
        data.index[601] = b;
        data.index[602] = c;
        data.index[603] = d;
        HrWaveResult res = runner.run_wave(data, {"A", "B", "C", "D"});
        CHECK(!data.index.at(601).active);
        CHECK(!data.index.at(602).active);
        CHECK(!data.index.at(603).active);
        CHECK_EQ(data.verified.at("hashB").source, std::string("satisfied"));
        CHECK_EQ(data.verified.at("hashC").source, std::string("not-listed"));
        CHECK_EQ(data.verified.at("hashD").source, std::string("absent"));
        CHECK_EQ(res.verified_count, 3);
        CHECK_EQ(res.releases_signed, 0);
        CHECK(data.wave.notes.find("终态冻结 3 条") != std::string::npos);
    }
    {
        FakeFetcher fetcher;
        fetcher.pages[base_url("A", 1)] = ok_resp(make_page({{702, "2026-09-22 04:00:00"}}, false));
        fetcher.pages[base_url("B", 1)] = ok_resp(make_page({}, false));
        fetcher.pages[base_url("C", 1)] = ok_resp(make_page({}, false));
        HrWaveConfig wc;
        HrWaveRunner runner(adapter, fetcher, wc, []() { return 12000.0; });
        HrSiteData data;
        HrEntry old;
        old.tid = 701;
        old.lane = "A";
        old.active = true;
        old.infohash_v1 = "sharedhash";
        data.index[701] = old;
        HrDownloaded got;
        got.tid = 702;
        got.infohash_v1 = "sharedhash";
        data.downloaded[702] = got;
        HrVerified old_ver;
        old_ver.infohash = "sharedhash";
        old_ver.tid = 701;
        old_ver.source = "not-listed";
        data.verified["sharedhash"] = old_ver;
        runner.run_wave(data, {"A", "B", "C"});
        CHECK(!data.index.at(701).active);
        CHECK(data.index.at(702).active);
        CHECK_EQ(data.index.at(702).infohash_v1, std::string("sharedhash"));
        CHECK_EQ(data.verified.count("sharedhash"), static_cast<std::size_t>(0));  // 命中撤销旧放行
        CHECK(data.wave.prev_a_tids.count(702) == 1);
        CHECK(data.wave.prev_a_tids.count(701) == 0);
    }
}

}  // namespace

int main() {
    test_bencode();
    test_parse_numeric();
    test_parse_html();
    test_adapters();
    test_store_and_module();
    test_site_views_global_gate();
    test_site_views_null_config_and_missing_or_corrupt();
    test_config_validation();
    test_wave_state_machine();
    return auto_qb::test::finish("hr");
}