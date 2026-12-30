#include "test_framework.hpp"

#include <chrono>
#include <set>
#include <string>

#include "auto_qb/tvshows/parser.hpp"

namespace {

using auto_qb::tvshows::KIND_DATE;
using auto_qb::tvshows::KIND_EPISODE;
using auto_qb::tvshows::KIND_SEASON_PACK;
using auto_qb::tvshows::KIND_UNKNOWN;
using auto_qb::tvshows::ParsedRelease;
using auto_qb::tvshows::internal::normalize_key;
using auto_qb::tvshows::parse_release;

ParsedRelease parse(const std::string& name) { return parse_release(name); }

int ep_start(const ParsedRelease& r) { return r.ep_start.value_or(-1); }
int ep_end(const ParsedRelease& r) { return r.ep_end.value_or(-1); }
int season(const ParsedRelease& r) { return r.season.value_or(-1); }

void check_episode(const std::string& name, int s, int start, int end) {
    const auto r = parse(name);
    CHECK_EQ(r.kind, std::string(KIND_EPISODE));
    CHECK_EQ(season(r), s);
    CHECK_EQ(ep_start(r), start);
    CHECK_EQ(ep_end(r), end);
}

}  // namespace

int main() {
    // --- Episode patterns ---------------------------------------------------
    check_episode("Show.Name.S01E05.1080p.WEB-DL.x264", 1, 5, -1);
    check_episode("Show Name S02E12 1080p", 2, 12, -1);
    check_episode("Show.Name.S01E05-E06.720p", 1, 5, 6);
    check_episode("Show.Name.S01E05E06", 1, 5, 6);
    check_episode("Show.Name.S01x05.1080p", 1, 5, -1);
    check_episode("Show.Name.1x05.1080p", 1, 5, -1);
    check_episode("【剧名】第5集 1080p", 1, 5, -1);
    check_episode("剧名 第05-08集", 1, 5, 8);
    check_episode("剧名 第5话", 1, 5, -1);
    check_episode("剧名 第五集", 1, 5, -1);
    // F13: CJK numeral carry (hundreds / two-ten / bare 十 / bare 百) and an
    // non-numeral character falling back to unknown.
    CHECK_EQ(ep_start(parse("Show 第一百零五集")), 105);
    CHECK_EQ(ep_start(parse("Show 第两百三十四集")), 234);
    CHECK_EQ(ep_start(parse("Show 第十集")), 10);
    CHECK_EQ(ep_start(parse("Show 第百集")), 100);
    CHECK_EQ(parse("Show 第甲集").kind, std::string(KIND_UNKNOWN));
    check_episode("Show.Name.EP05.1080p", 1, 5, -1);
    check_episode("Show.Name.E05.1080p", 1, 5, -1);
    check_episode("Show Name Episode 5", 1, 5, -1);
    check_episode("Show.Name.E1080.1080p", 1, 1080, -1);

    // F3: the non-bare start group is validated (S01E00 / 1x00 rejected); the
    // embedded season is carried verbatim (S00E05 -> season 0, ep 5).
    CHECK_EQ(parse("Show.S01E00").kind, std::string(KIND_UNKNOWN));
    CHECK_EQ(parse("Show.1x00").kind, std::string(KIND_UNKNOWN));
    {
        const auto r = parse("Show.S00E05");
        CHECK_EQ(r.kind, std::string(KIND_EPISODE));
        CHECK_EQ(season(r), 0);
        CHECK_EQ(ep_start(r), 5);
    }
    // F4: the dash bare form accepts an alphanumeric left neighbor; only a CJK
    // left neighbor is rejected (Python (?<![\u4e00-\u9fff])).
    {
        const auto r = parse("Show-05");
        CHECK_EQ(r.kind, std::string(KIND_EPISODE));
        CHECK_EQ(ep_start(r), 5);
        CHECK_EQ(r.title, "Show");
    }

    // Glued title-side E is not recognized (file-list family owns that).
    CHECK_EQ(parse("ShowE05.mkv").kind, std::string(KIND_UNKNOWN));
    CHECK(parse("Show.webdl5.1080p").kind != std::string(KIND_EPISODE));

    // Resolution glued to the range end drops to a single episode.
    {
        const auto r = parse("Show.Name.S01E05-1080p");
        CHECK_EQ(ep_start(r), 5);
        CHECK_EQ(ep_end(r), -1);
    }

    // Episode before season: global fallback scan, season from name marker.
    {
        const auto r = parse("Show E05 S01 1080p");
        CHECK_EQ(r.kind, std::string(KIND_EPISODE));
        CHECK_EQ(season(r), 1);
        CHECK_EQ(ep_start(r), 5);
        CHECK(!r.season_inferred);
    }

    // Fallback S1 carries the inferred flag; a name marker does not.
    for (const auto& name : {"剧名 第5集", "Show.Name.EP05.1080p", "Show - 05 [1080p]", "Show [05]"}) {
        const auto r = parse(name);
        CHECK_EQ(r.kind, std::string(KIND_EPISODE));
        CHECK_EQ(season(r), 1);
        CHECK(r.season_inferred);
    }
    CHECK(!parse("Show.Name.S01E05").season_inferred);
    CHECK(!parse("Show.Name.S01x05").season_inferred);
    CHECK(!parse("Show E05 S01 1080p").season_inferred);

    // Later same-form markers do not participate in the title cut.
    {
        const auto r = parse("Show.Name.S01E05.S01E06");
        CHECK_EQ(r.key, "show name");
        CHECK_EQ(ep_start(r), 5);
    }

    // --- Season patterns ----------------------------------------------------
    CHECK_EQ(season(parse("Show.Name.S01.1080p.BluRay")), 1);
    CHECK_EQ(season(parse("Show Name Season 2 1080p")), 2);
    CHECK_EQ(season(parse("Show.Name.S12.Complete")), 12);
    CHECK_EQ(season(parse("剧名 第一季 4K")), 1);
    CHECK_EQ(season(parse("剧名 第十二季")), 12);
    CHECK_EQ(season(parse("Show 2nd Season - 05 [1080p]")), 2);
    CHECK_EQ(season(parse("番名 第2期 1080p")), 2);

    // F13: invalid early marker is skipped; the first valid season marker wins,
    // a later 2nd Season does not override it.
    {
        const auto r = parse("Show S00 Season 5 2nd Season");
        CHECK_EQ(r.kind, std::string(KIND_SEASON_PACK));
        CHECK_EQ(season(r), 5);
        CHECK_EQ(r.title, "Show S00");
        CHECK_EQ(r.key, "show s00");
    }

    // Season / episode bounds: 0 and out-of-range are rejected.
    CHECK_EQ(parse("Show.S00.Complete").kind, std::string(KIND_UNKNOWN));
    CHECK_EQ(season(parse("Show.S99.Complete")), 99);
    CHECK_EQ(parse("Show 第百季").kind, std::string(KIND_UNKNOWN));
    CHECK_EQ(parse("Show.E0").kind, std::string(KIND_UNKNOWN));
    CHECK_EQ(parse("Show 第0集").kind, std::string(KIND_UNKNOWN));

    {
        const auto r = parse("Show.Name.S01.Complete.1080p.BluRay");
        CHECK_EQ(r.kind, std::string(KIND_SEASON_PACK));
        CHECK_EQ(season(r), 1);
        CHECK(!r.ep_start.has_value());
        CHECK_EQ(r.key, "show name");
    }

    for (const auto& name : {"Show.Name.S01-S04.Complete", "剧名 第1-4季 合集", "Show.Name.S01-S02"}) {
        CHECK_EQ(parse(name).kind, std::string(KIND_UNKNOWN));
    }

    // F5: a glued alnum prefix must not trigger the multi-season interception
    // (Python (?<![A-Za-z0-9]) on the S-shaped forms).
    {
        const auto r = parse("Show.abcS01-S04");
        CHECK(r.kind != std::string(KIND_UNKNOWN));
        CHECK_EQ(season(r), 4);
    }

    // --- Date ----------------------------------------------------------------
    {
        const auto r = parse("Show.Name.2026.09.15.1080p.WEB.h264");
        CHECK_EQ(r.kind, std::string(KIND_DATE));
        CHECK_EQ(r.date.value_or(""), "2026-09-15");
        CHECK(!r.season.has_value());
        CHECK_EQ(r.key, "show name");
    }
    CHECK_EQ(parse("Show.Name.2023.13.99.1080p").kind, std::string(KIND_UNKNOWN));
    CHECK_EQ(parse("Show.Name.S01E05.2026.09.15.1080p").kind, std::string(KIND_EPISODE));
    {
        const auto r = parse("Show.2023.13.99.2026.09.15");
        CHECK_EQ(r.kind, std::string(KIND_DATE));
        CHECK_EQ(r.date.value_or(""), "2026-09-15");
    }

    // --- Bare numbers -------------------------------------------------------
    {
        const auto r = parse("[SubGroup] Show Name - 05 [1080p][HEVC]");
        CHECK_EQ(r.kind, std::string(KIND_EPISODE));
        CHECK_EQ(season(r), 1);
        CHECK_EQ(ep_start(r), 5);
        CHECK_EQ(r.title, "Show Name");
    }
    {
        const auto r = parse("[SubGroup][Show Name][05][v2][1080p]");
        CHECK_EQ(r.kind, std::string(KIND_EPISODE));
        CHECK_EQ(season(r), 1);
        CHECK_EQ(ep_start(r), 5);
        CHECK_EQ(r.title, "Show Name");
    }
    CHECK_EQ(ep_start(parse("Show Name (07) [1080p]")), 7);

    for (const auto& name : {"[Group] Show - 1080 [1080p]", "[Group] Show - 2023 [1080p]",
                             "[Group] Show [2023] [1080p]"}) {
        CHECK_EQ(parse(name).kind, std::string(KIND_UNKNOWN));
    }

    for (const auto& name : {"[00]", "Show - 00", "Show [00]"}) {
        const auto r = parse(name);
        CHECK(r.kind != std::string(KIND_EPISODE));
        CHECK(ep_start(r) != 0);
    }
    CHECK_EQ(ep_start(parse("[01]")), 1);
    CHECK_EQ(ep_start(parse("Show - 01 [1080p]")), 1);

    CHECK_EQ(parse("Oceans.11.2001.1080p.BluRay").kind, std::string(KIND_UNKNOWN));
    {
        const auto r = parse("Show Name S2 - 05 [1080p]");
        CHECK_EQ(r.kind, std::string(KIND_EPISODE));
        CHECK_EQ(season(r), 2);
        CHECK_EQ(ep_start(r), 5);
        CHECK_EQ(r.key, "show name");
    }

    // --- Title / key ---------------------------------------------------------
    CHECK_EQ(parse("[Group] Show Name S01E05").key, "show name");
    CHECK_EQ(parse("[SubGroup][Show Name][05][1080p]").title, "Show Name");
    CHECK_EQ(parse("【剧名】第1集").key, "剧名");
    // F13: the fullwidth-bracket opener/closer pair is peeled off the title.
    CHECK_EQ(parse("【剧名】第1集").title, "剧名");

    // F6: a bracket prefix strips only clean 1..64-char bracket-free content;
    // nested brackets or over-length content keep the whole segment.
    CHECK_EQ(parse("[Ab] Title - 05").title, "Title");
    CHECK_EQ(parse("[A[B]C]").kind, std::string(KIND_UNKNOWN));
    CHECK_EQ(parse("[A[B]C]").key, "a b c");
    {
        const std::string long_bracket = "[" + std::string(65, 'X') + "] Title";
        CHECK_EQ(parse(long_bracket).kind, std::string(KIND_UNKNOWN));
    }

    CHECK_EQ(parse("剧名 4K 中字 第1集").key, "剧名");
    CHECK_EQ(parse("Show.Name.WEB-DL.DDP5.1.HDR.x265.S01E05").key, "show name");
    CHECK_EQ(parse("Show Name 1080p 中字 E05").key, "show name");

    // F7: token-level bigram noise pairs (dual audio / dd plus / hdr10 plus) are
    // removed together, both mid-title and at the tail; chained bigrams must
    // terminate. Mirrors the Python _normalize_key守阵.
    CHECK_EQ(normalize_key("Show Dual Audio 1080p"), "show 1080p");
    CHECK_EQ(normalize_key("Show DD Plus 1080p"), "show 1080p");
    CHECK_EQ(normalize_key("Show HDR10 Plus 1080p"), "show 1080p");
    CHECK_EQ(normalize_key("Show Dual Audio"), "show");
    CHECK_EQ(normalize_key("Show DD Plus"), "show");
    CHECK_EQ(normalize_key("Show HDR10 Plus"), "show");
    CHECK_EQ(normalize_key("Show Dual Audio HDR10 Plus 1080p"), "show 1080p");

    // Traditional 話 episode marker and fullwidth title folding.
    CHECK_EQ(ep_start(parse("番名 第5話")), 5);
    CHECK_EQ(parse("Ｓｈｏｗ Ｎａｍｅ").key, "show name");

    // Identity diffs (year / country / sequel number) stay in the key.
    {
        std::set<std::string> keys;
        keys.insert(parse("Show Name 2019 S01E05").key);
        keys.insert(parse("Show.Name.(US).S01E05").key);
        keys.insert(parse("Show Name 2 S01E05").key);
        keys.insert(parse("Show.Name.S01E05").key);
        CHECK_EQ(keys.size(), static_cast<size_t>(4));
    }

    // Same show, variant spellings collapse to one key.
    {
        std::set<std::string> keys;
        keys.insert(parse("Show.Name.S01E05.1080p.WEB-DL.x264-GROUP").key);
        keys.insert(parse("show name s01e05").key);
        keys.insert(parse("Show Name S01E05 2160p HDR 内嵌").key);
        keys.insert(parse("[GROUP] Show Name - 05 [1080p]").key);
        CHECK_EQ(keys.size(), static_cast<size_t>(1));
    }
    {
        std::set<std::string> keys;
        keys.insert(parse("【剧名】第5集").key);
        keys.insert(parse("剧名.第5集.1080p").key);
        keys.insert(parse("剧名 第五集").key);
        CHECK_EQ(keys.size(), static_cast<size_t>(1));
    }

    // --- Unknown / keyless ---------------------------------------------------
    for (const auto& name : {"Some.Movie.2023.1080p.BluRay.x265", "Some.Movie.2019.2160p",
                             "Oceans.11.2001.1080p.BluRay"}) {
        CHECK_EQ(parse(name).kind, std::string(KIND_UNKNOWN));
    }
    for (const auto& name : {"", "   ", "1080p.WEB-DL.x264"}) {
        CHECK(parse(name).key.empty());
    }

    // --- Episode key forms ---------------------------------------------------
    {
        auto k = parse("Show S01E05").episode_key();
        CHECK(k.type == decltype(k)::Type::Ep);
        CHECK_EQ(k.a, 5);
        k = parse("Show S01E05-E08").episode_key();
        CHECK(k.type == decltype(k)::Type::Range);
        CHECK_EQ(k.a, 5);
        CHECK_EQ(k.b, 8);
        k = parse("Show.Name.S01.Complete").episode_key();
        CHECK(k.type == decltype(k)::Type::Pack);
        k = parse("Show.Name.2026.09.15.1080p").episode_key();
        CHECK(k.type == decltype(k)::Type::Date);
        CHECK_EQ(k.date, "2026-09-15");
    }

    // --- W3 long-tail --------------------------------------------------------
    for (const auto& name : {"[01]", "[01] Show Name"}) {
        const auto r = parse(name);
        CHECK(r.key.empty());
        CHECK(r.title.empty());
    }
    {
        const auto r = parse("[Subs][RAW][05]");
        CHECK_EQ(r.title, "RAW");
        CHECK_EQ(r.kind, std::string(KIND_EPISODE));
        CHECK_EQ(season(r), 1);
        CHECK_EQ(ep_start(r), 5);
    }
    CHECK_EQ(parse("Show: Name").key, "show name");
    CHECK_EQ(parse("Re:Zero").key, "re zero");

    {
        const auto r = parse("[05] Show S2 - 05 [1080p]");
        CHECK_EQ(r.title, "Show");
        CHECK_EQ(r.key, "show");
        CHECK_EQ(season(r), 2);
        CHECK_EQ(ep_start(r), 5);
    }
    CHECK_EQ(ep_end(parse("Show.Name.S01E05-999")), 999);

    CHECK_EQ(parse("[Group] Show - 1900 [1080p]").kind, std::string(KIND_UNKNOWN));
    CHECK_EQ(parse("[Group] Show - 2099 [1080p]").kind, std::string(KIND_UNKNOWN));
    CHECK_EQ(ep_start(parse("Show - 2100 [1080p]")), 2100);

    CHECK_EQ(ep_start(parse("Show.Name.E9999")), 9999);
    CHECK_EQ(ep_end(parse("Show.Name.S01E05-1000")), -1);

    // Paired brackets kept on the title tail; unbalanced ones peeled.
    CHECK_EQ(parse("Show.Name.(US).S01E05").title, "Show Name (US)");
    CHECK_EQ(parse("Show.Name.(UK).S01E05").title, "Show Name (UK)");
    CHECK_EQ(parse("Show.Name.[Group].S01E05").title, "Show Name [Group]");
    CHECK_EQ(parse("Show.Name.US).S01E05").title, "Show Name US");
    CHECK_EQ(parse("Show.Name. - S01E05").title, "Show Name");

    {
        const auto r = parse("[Show][Subs][05]");
        CHECK_EQ(r.title, "Show");
        CHECK_EQ(r.key, "show");
        CHECK_EQ(r.kind, std::string(KIND_EPISODE));
        CHECK_EQ(season(r), 1);
        CHECK_EQ(ep_start(r), 5);
    }

    // --- Performance: a 120-digit run must not hang --------------------------
    {
        const auto t0 = std::chrono::steady_clock::now();
        const std::string long_name = "Show.Name." + std::string(120, '1') + ".E05";
        const auto r = parse(long_name);
        const auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::steady_clock::now() - t0).count();
        CHECK_EQ(ep_start(r), 5);
        CHECK(elapsed < 10000);
    }

    // F1: oversized names bypass the LRU (no long-key retention) yet still parse.
    {
        const std::string giant = "Show Name S01E05" + std::string(4100, 'z');
        const auto r = parse(giant);
        CHECK_EQ(ep_start(r), 5);
    }

    return auto_qb::test::finish("test_tvshows");
}
