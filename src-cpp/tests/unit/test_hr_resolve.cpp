#include "test_framework.hpp"

#include <optional>
#include <string>
#include <vector>

#include "auto_qb/hr/resolve.hpp"

namespace {

using namespace auto_qb::hr;

HrEntry make_entry(const std::string& lane, const std::string& h1,
                   const std::string& h2 = "", bool active = true) {
    HrEntry e;
    e.lane = lane;
    e.infohash_v1 = h1;
    e.infohash_v2 = h2;
    e.active = active;
    return e;
}

HrVerified make_verified(const std::string& h, const std::string& source, double ts) {
    HrVerified v;
    v.infohash = h;
    v.source = source;
    v.verified_ts = ts;
    return v;
}

void test_four_row_table() {
    // 行 1: 清单 A 档命中 → HR。
    {
        HrSiteView view;
        view.site = "site_a";
        HrEntry a = make_entry("A", "h1");
        a.remain_seconds = 7200;
        view.lane_a["h1"] = a;
        const auto j = judge_record(&view, {"h1", ""}, std::nullopt);
        CHECK(j.has_value());
        CHECK(j->identity == HrIdentity::Hr);
        CHECK_EQ(j->state_text(), std::string("受管束"));
        CHECK(j->reason.find("清单命中·考察中(档位 A") != std::string::npos);
        CHECK(j->reason.find("还差 2h") != std::string::npos);
        CHECK(j->facts.has_value());
        CHECK_EQ(j->facts->lane, std::string("A"));
        CHECK_EQ(j->facts->remain_seconds.value(), 7200LL);
    }
    // 行 2: 终态 B/C/D 均放行, 来源分别 satisfied / 空 / absent。
    {
        HrSiteView view;
        view.site = "site_b";
        view.lane_terminal["hB"] = make_entry("B", "hB");
        view.lane_terminal["hC"] = make_entry("C", "hC");
        view.lane_terminal["hD"] = make_entry("D", "hD");
        const auto jb = judge_record(&view, {"hB"}, std::nullopt);
        CHECK(jb.has_value());
        CHECK(jb->identity == HrIdentity::Released);
        CHECK_EQ(jb->released_src, kSourceSatisfied);
        CHECK_EQ(jb->site_satisfied.value(), true);
        const auto jc = judge_record(&view, {"hC"}, std::nullopt);
        CHECK(jc.has_value());
        CHECK(jc->identity == HrIdentity::Released);
        CHECK_EQ(jc->released_src, std::string(""));
        CHECK_EQ(jc->site_satisfied.value(), false);
        const auto jd = judge_record(&view, {"hD"}, std::nullopt);
        CHECK(jd.has_value());
        CHECK(jd->identity == HrIdentity::Released);
        CHECK_EQ(jd->released_src, kSourceExempt);
        CHECK(!jd->site_satisfied.has_value());
    }
    // 行 3: 放行记录未列出 → Released, source not-listed。
    {
        HrSiteView view;
        view.site = "site_v";
        view.verified["hV"] = make_verified("hV", kSourceNotListed, 1700000000.0);
        const auto j = judge_record(&view, {"hV"}, std::nullopt);
        CHECK(j.has_value());
        CHECK(j->identity == HrIdentity::Released);
        CHECK_EQ(j->released_src, kSourceNotListed);
        CHECK(j->reason.find("放行记录") != std::string::npos);
    }
    // 行 4: 无证据 → NoEvidence, notes 兜底。
    {
        HrSiteView view;
        view.site = "site_n";
        view.notes = "站点临时不可用";
        const auto j = judge_record(&view, {"hX"}, std::nullopt);
        CHECK(j.has_value());
        CHECK(j->identity == HrIdentity::NoEvidence);
        CHECK_EQ(j->reason, std::string("站点临时不可用"));
        CHECK_EQ(j->state_text(), std::string("无站点证据(本地兜底)"));
    }
    // 视图空 / listing=none → 本模块不适用(nullopt)。
    CHECK(!judge_record(nullptr, {"h1"}, std::nullopt).has_value());
    HrSiteView none;
    none.listing = "none";
    CHECK(!judge_record(&none, {"h1"}, std::nullopt).has_value());
}

void test_rank_and_tie() {
    // 双 hash 保守合并: HR 优先于 Released。
    {
        HrSiteView view;
        view.lane_a["hHR"] = make_entry("A", "hHR");
        view.lane_terminal["hRel"] = make_entry("B", "hRel");
        const auto j = judge_record(&view, {"hRel", "hHR"}, std::nullopt);
        CHECK(j.has_value());
        CHECK(j->identity == HrIdentity::Hr);
    }
    // HR/HR 平局: 取 remain_seconds 更小者。
    {
        HrSiteView view;
        HrEntry early = make_entry("A", "hA");
        early.remain_seconds = 3600;
        HrEntry later = make_entry("A", "hB");
        later.remain_seconds = 1800;
        view.lane_a["hA"] = early;
        view.lane_a["hB"] = later;
        const auto j = judge_record(&view, {"hA", "hB"}, std::nullopt);
        CHECK(j.has_value());
        CHECK_EQ(j->facts->remain_seconds.value(), 1800LL);
    }
    // Released 平局: C 档恒保留。
    {
        HrSiteView view;
        view.lane_terminal["hC"] = make_entry("C", "hC");
        view.lane_terminal["hB"] = make_entry("B", "hB");
        const auto j = judge_record(&view, {"hB", "hC"}, std::nullopt);
        CHECK(j.has_value());
        CHECK_EQ(j->facts->lane, std::string("C"));
    }
    // Released 非 C: 强度 exempt(3) > satisfied(2) > 缺席(1)。
    {
        HrSiteView view;
        view.verified["hEx"] = make_verified("hEx", kSourceExempt, 1.0);
        view.verified["hSa"] = make_verified("hSa", kSourceSatisfied, 1.0);
        const auto j = judge_record(&view, {"hSa", "hEx"}, std::nullopt);
        CHECK(j.has_value());
        CHECK_EQ(j->released_src, kSourceExempt);
    }
}

void test_safety_display() {
    HrJudgement hr;
    hr.identity = HrIdentity::Hr;
    const auto s_hr = safety_display(&hr, false, false);
    CHECK_EQ(s_hr.safety, std::string("danger"));
    CHECK_EQ(s_hr.src, std::string("site_scope"));
    CHECK_EQ(s_hr.text, std::string("在线·考察中"));

    // 无证据三态: 达标 / 触发 / 疑似辅种。
    HrJudgement none;
    none.identity = HrIdentity::NoEvidence;
    const auto n_safe = safety_display(&none, false, true);
    CHECK_EQ(n_safe.safety, std::string("safe"));
    CHECK_EQ(n_safe.src, std::string("local"));
    CHECK_EQ(n_safe.text, std::string("本地·达标"));
    const auto n_danger = safety_display(&none, true, false);
    CHECK_EQ(n_danger.safety, std::string("danger"));
    CHECK_EQ(n_danger.text, std::string("本地·未达标"));
    const auto n_warn = safety_display(&none, false, false);
    CHECK_EQ(n_warn.safety, std::string("warning"));
    CHECK_EQ(n_warn.text, std::string("本地·未达标(疑似辅种)"));
    // judged=null 同 NoEvidence 口径。
    const auto n_null = safety_display(nullptr, false, true);
    CHECK_EQ(n_null.safety, std::string("safe"));

    // 放行按 facts 档位: B / C / D。
    HrJudgement rel_b;
    rel_b.identity = HrIdentity::Released;
    rel_b.facts = HrSiteFacts::of(make_entry("B", "x"));
    const auto rb = safety_display(&rel_b, false, false);
    CHECK_EQ(rb.safety, std::string("safe"));
    CHECK_EQ(rb.src, std::string("site_satisfied"));
    CHECK_EQ(rb.text, std::string("在线·已达标"));

    HrJudgement rel_c;
    rel_c.identity = HrIdentity::Released;
    rel_c.facts = HrSiteFacts::of(make_entry("C", "x"));
    const auto rc = safety_display(&rel_c, false, false);
    CHECK_EQ(rc.safety, std::string("failed"));
    CHECK_EQ(rc.src, std::string("site_unsatisfied"));
    CHECK_EQ(rc.text, std::string("在线·未达标(终态)"));

    HrJudgement rel_d;
    rel_d.identity = HrIdentity::Released;
    rel_d.facts = HrSiteFacts::of(make_entry("D", "x"));
    const auto rd = safety_display(&rel_d, false, false);
    CHECK_EQ(rd.safety, std::string("safe"));
    CHECK_EQ(rd.src, std::string("site_exempt"));
    CHECK_EQ(rd.text, std::string("在线·已免罪"));

    // 无 facts 按 released_src: exempt / satisfied / 其余。
    HrJudgement nofacts_ex;
    nofacts_ex.identity = HrIdentity::Released;
    nofacts_ex.released_src = kSourceExempt;
    CHECK_EQ(safety_display(&nofacts_ex, false, false).src, std::string("site_exempt"));
    HrJudgement nofacts_sa;
    nofacts_sa.identity = HrIdentity::Released;
    nofacts_sa.released_src = kSourceSatisfied;
    CHECK_EQ(safety_display(&nofacts_sa, false, false).src, std::string("site_satisfied"));
    HrJudgement nofacts_rel;
    nofacts_rel.identity = HrIdentity::Released;
    nofacts_rel.released_src = kSourceNotListed;
    const auto rr = safety_display(&nofacts_rel, false, false);
    CHECK_EQ(rr.safety, std::string("safe"));
    CHECK_EQ(rr.src, std::string("site_released"));
    CHECK_EQ(rr.text, std::string("在线·已核实，安全放行"));
}

void test_anchor_drift() {
    HrSiteView view;
    view.verified["h"] = make_verified("h", kSourceSatisfied, 1.0);
    HrAnchor anchor;
    anchor.added_on = 111;
    anchor.downloaded = 2048;
    anchor.completion_on = 100;
    anchor.progress = 0.5;
    view.verified["h"].anchor_added_on = 222;  // 与锚点不一致 → 漂移。
    const auto j = judge_record(&view, {"h"}, anchor);
    CHECK(j.has_value());
    CHECK(j->identity == HrIdentity::NoEvidence);
    CHECK(j->reason.find("锚点漂移") != std::string::npos);
}

void test_build_site_view() {
    HrSiteData data;
    data.revision = 7;
    data.wave.healthy_ts = 333.0;
    data.wave.notes = "wave-notes";

    // active A: 双 hash 都入 lane_a。
    HrEntry a;
    a.tid = 1;
    a.lane = "A";
    a.active = true;
    a.infohash_v1 = "h-a1";
    a.infohash_v2 = "h-a2";
    data.index[1] = a;

    // inactive: 整行剔除, 不入任何表。
    HrEntry off;
    off.tid = 2;
    off.lane = "A";
    off.active = false;
    off.infohash_v1 = "h-off";
    data.index[2] = off;

    // 终态档 B/C/D 分流到 lane_terminal。
    HrEntry b; b.tid = 3; b.lane = "B"; b.active = true; b.infohash_v1 = "h-b"; data.index[3] = b;
    HrEntry c; c.tid = 4; c.lane = "C"; c.active = true; c.infohash_v1 = "h-c"; data.index[4] = c;
    HrEntry d; d.tid = 5; d.lane = "D"; d.active = true; d.infohash_v1 = "h-d"; data.index[5] = d;

    // 未知 lane: 剔除。
    HrEntry x; x.tid = 6; x.lane = "X"; x.active = true; x.infohash_v1 = "h-x"; data.index[6] = x;

    HrVerified v;
    v.infohash = "h-ver";
    v.verified_ts = 1700000000.0;
    v.source = kSourceNotListed;
    data.verified["h-ver"] = v;

    const HrSiteView view = build_site_view("site-x", "list", data, "ok", 123.0);

    CHECK_EQ(view.site, std::string("site-x"));
    CHECK_EQ(view.listing, std::string("list"));
    CHECK_EQ(view.revision, 7LL);
    CHECK_EQ(view.channel_state, std::string("ok"));
    CHECK_EQ(view.generated_at, 123.0);
    CHECK_EQ(view.healthy_ts, 333.0);
    CHECK_EQ(view.notes, std::string("wave-notes"));

    // lane_a: 仅 active A 行, v1/v2 双 hash 均入表。
    CHECK_EQ(view.lane_a.size(), static_cast<std::size_t>(2));
    CHECK(view.lane_a.count("h-a1") == 1);
    CHECK(view.lane_a.count("h-a2") == 1);
    CHECK(view.lane_a.count("h-off") == 0);
    CHECK_EQ(view.lane_a.at("h-a1").tid, 1);

    // lane_terminal: B/C/D 三档; 未知 lane X 剔除。
    CHECK_EQ(view.lane_terminal.size(), static_cast<std::size_t>(3));
    CHECK(view.lane_terminal.count("h-b") == 1);
    CHECK(view.lane_terminal.count("h-c") == 1);
    CHECK(view.lane_terminal.count("h-d") == 1);
    CHECK(view.lane_terminal.count("h-x") == 0);

    // verified 整体拷贝。
    CHECK_EQ(view.verified.size(), static_cast<std::size_t>(1));
    CHECK(view.verified.count("h-ver") == 1);
    CHECK_EQ(view.verified.at("h-ver").source, std::string(kSourceNotListed));
}

void test_empty_infohash_identity_missing() {
    HrSiteView view;
    view.site = "site-z";
    const auto j = judge_record(&view, {"", ""}, std::nullopt);
    CHECK(j.has_value());
    CHECK(j->identity == HrIdentity::NoEvidence);
    CHECK_EQ(j->reason, std::string("身份缺位(infohash 未回填)"));
    CHECK_EQ(j->site, std::string("site-z"));
}

void test_drift_reason_branches() {
    // 无锚点快照: 不据此作废, 返回空串。
    {
        HrVerified ver;  // 全零 = 无快照
        HrAnchor anchor;
        anchor.added_on = 111;
        anchor.downloaded = 2048;
        CHECK_EQ(anchor.drift_reason(ver), std::string(""));
    }
    // added_on 变化。
    {
        HrVerified ver;
        ver.anchor_added_on = 222;
        HrAnchor anchor;
        anchor.added_on = 111;
        CHECK(anchor.drift_reason(ver).find("added_on 变化") != std::string::npos);
    }
    // downloaded 变小。
    {
        HrVerified ver;
        ver.anchor_downloaded = 2048;
        HrAnchor anchor;
        anchor.downloaded = 1024;
        CHECK(anchor.drift_reason(ver).find("downloaded 变小") != std::string::npos);
    }
    // downloaded 增长。
    {
        HrVerified ver;
        ver.anchor_downloaded = 1024;
        HrAnchor anchor;
        anchor.downloaded = 2048;
        CHECK(anchor.drift_reason(ver).find("downloaded 增长") != std::string::npos);
    }
    // completion_on 变化。
    {
        HrVerified ver;
        ver.anchor_completion_on = 500;
        HrAnchor anchor;
        anchor.completion_on = 400;
        CHECK(anchor.drift_reason(ver).find("completion_on 变化") != std::string::npos);
    }
    // progress 退回。
    {
        HrVerified ver;
        ver.anchor_progress = 0.8;
        HrAnchor anchor;
        anchor.progress = 0.5;
        CHECK(anchor.drift_reason(ver).find("progress 退回") != std::string::npos);
    }
    // 全部一致: 空串。
    {
        HrVerified ver;
        ver.anchor_added_on = 111;
        ver.anchor_downloaded = 2048;
        ver.anchor_completion_on = 100;
        ver.anchor_progress = 0.5;
        HrAnchor anchor;
        anchor.added_on = 111;
        anchor.downloaded = 2048;
        anchor.completion_on = 100;
        anchor.progress = 0.5;
        CHECK_EQ(anchor.drift_reason(ver), std::string(""));
    }
}

}  // namespace

int main() {
    test_four_row_table();
    test_rank_and_tie();
    test_safety_display();
    test_anchor_drift();
    test_build_site_view();
    test_empty_infohash_identity_missing();
    test_drift_reason_branches();
    return auto_qb::test::finish("hr_resolve");
}

