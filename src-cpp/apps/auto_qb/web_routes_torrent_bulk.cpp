#include "web_routes.hpp"
#include "skip_bulk_tracker.hpp"
#include <algorithm>
#include <cctype>
#include <limits>
#include <set>
#include <tuple>
#include "auto_qb/contracts/error_event_ring.hpp"
#include "auto_qb/grouping/module.hpp"
#include "auto_qb/ops/module.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/relocate/module.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"

namespace auto_qb::app {
namespace {
using Json = contracts::WebJson;
using grouping::GroupingModule;
using Key = grouping::GroupKey;
constexpr const char* kSkipGate = "跳检菜单未启用(配置键 web.skip_check_menu)";
constexpr const char* kRelGate = "整组迁移未启用(配置键 relocate.enabled)";
constexpr const char* kNote = "将清空全部迁移历史记录: 最近保留的成功记录、失败与已取消的记录一并删除, 不可恢复;在途迁移不受影响。确认清空?";
constexpr std::size_t kMaxAddFiles = 50, kMaxAddBytes = 10 * 1024 * 1024;
inline std::string trim(std::string s) {
    auto ws = [](unsigned char c) { return std::isspace(c) != 0; };
    while (!s.empty() && ws(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
    while (!s.empty() && ws(static_cast<unsigned char>(s.back()))) s.pop_back();
    return s;
}
bool safe_text(const std::string& s) { return !has_forbidden_separator(s, false); }
bool valid_url(const std::string& u) {
    return safe_text(u) && (u.rfind("magnet:", 0) == 0 || u.rfind("http://", 0) == 0 || u.rfind("https://", 0) == 0);
}
void set_error(WebCommandProcessResult& o, int s, const std::string& c, const std::string& d) {
    o.http_status = s; o.error_code = c; o.error = d;
    o.result = {{"detail", d}, {"http_status", s}, {"error_code", c}, {"code", c}};
}
contracts::HttpResponse bad(const std::string& d, const char* c = "invalid_payload") { return route_error_response(400, d, c); }
bool begin_body(const contracts::HttpRequest& r, Json& b, contracts::HttpResponse& e) {
    b = parse_body(r.body); if (!b.is_null()) return true;
    e = bad("请求体必须是合法 JSON 对象", "invalid_json"); return false;
}
bool begin_hash(const contracts::HttpRequest& r, const WebRouteDeps& d, std::string& h, Json& b, contracts::HttpResponse& e) {
    return require_torrent_param(r, d, h, e) && begin_body(r, b, e);
}
bool list_param(const Json& b, const char* k, const char* noun, const Json*& out, contracts::HttpResponse& e) {
    if (list_field(b, k, out)) return true;
    e = bad(std::string(k) + " 必须是数组(issue 26-11-07-0536: 字符串会被逐字符拆成伪 " + noun + ")"); return false;
}
std::vector<std::string> str_list(const Json& b, const char* k, const char* noun, bool strip,
                                  contracts::HttpResponse& e, bool forbid_comma = false) {
    const Json* a = nullptr; std::vector<std::string> v;
    if (!list_param(b, k, noun, a, e) || !a) return {};
    for (const auto& x : *a) {
        if (!x.is_string()) { e = bad(std::string(k) + " 元素必须是字符串"); return {}; }
        std::string s = trim(x.get<std::string>());
        if (s.empty()) continue;
        if (!(forbid_comma ? valid_tag_name(s) : valid_category_name(s))) {
            e = bad(std::string(k) + (forbid_comma ? " 元素含逗号或控制字符" : " 元素含控制字符"), "invalid_separator"); return {};
        }
        v.push_back(strip ? s : x.get<std::string>());
    }
    return v;
}
bool rel_http(const WebRouteDeps& d, contracts::HttpResponse& e) {
    auto c = current_config(d); if (c && c->relocate.enabled) return true;
    e = route_error_response(403, kRelGate, "relocate_disabled"); return false;
}
bool rel_cmd(const WebRouteDeps& d, WebCommandProcessResult& o) {
    auto c = current_config(d); if (c && c->relocate.enabled) return true;
    set_error(o, 403, "relocate_disabled", kRelGate); return false;
}
bool is_short_key(const std::string& k) {
    return k.size() == 32 && std::all_of(k.begin(), k.end(), [](unsigned char c) { return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'); });
}
// Snapshot-derived group key (mirrors S4 group_key_of_record / Python group_key_fingerprint).
Key group_key_of(const contracts::Torrent& t) {
    const std::string dir = GroupingModule::path_normalize(t.save_path);
    const std::string prefix = dir.empty() || dir.back() == '/' ? dir : dir + "/";
    std::set<std::string> rels;
    for (const std::string& p : {t.content_path, t.root_path}) {
        const std::string np = GroupingModule::path_normalize(p);
        if (np.size() > prefix.size() && np.compare(0, prefix.size(), prefix) == 0) rels.insert(np.substr(prefix.size()));
    }
    if (!t.name.empty()) rels.insert(GroupingModule::path_normalize(t.name));
    Key key; key.save_path = dir; key.files.assign(rels.begin(), rels.end()); return key;
}
// 模块事实源: 该记录已登记到模块索引时短键取模块 GroupKey; 缺位/未分配回落快照近似键。
std::string short_key_of(const WebRouteDeps& d, const contracts::Torrent& t) {
    if (d.grouping) {
        if (const auto k = d.grouping->key_of_member(t.id)) return GroupingModule::group_short_key(*k);
    }
    return GroupingModule::group_short_key(group_key_of(t));
}
std::string short_key_of(const contracts::Torrent& t) { return GroupingModule::group_short_key(group_key_of(t)); }
bool resolve_key(const WebRouteDeps& d, const std::string& k, std::string& code, std::string& msg) {
    if (!is_short_key(k)) { code = "invalid_group_key"; msg = "分组标识无效"; return false; }
    if (!d.store || !d.grouping) { code = "grouping_unavailable"; msg = "分组模块未接线"; return false; }
    for (const auto& r : *d.store->snapshot()) if (short_key_of(d, r) == k) return true;
    code = "group_not_found"; msg = "分组已变更, 请刷新页面"; return false;
}
int err_status(const std::string& c) {
    if (c == "group_not_found" || c == "torrent_not_found") return 404;
    return c == "grouping_unavailable" ? 503 : 400;
}
contracts::HttpResponse key_error(const std::string& c, const std::string& m) { return route_error_response(err_status(c), m, c); }
std::vector<std::string> expand_key(const WebRouteDeps& d, const std::string& k) {
    const auto snap = d.store->snapshot();
    for (const auto& r : *snap) if (short_key_of(d, r) == k) return snapshot_group_members(*snap, r.id, d.grouping);
    return {};
}
// Python _partial_groups_of D2 predicate: real group, some selected, group key not selected.
std::string partial_group(const WebRouteDeps& d, const std::vector<std::string>& known,
                          const std::set<std::string>& covered, const char* verb) {
    if (!d.grouping || !d.store) return "write_gate_unavailable";
    const auto snap = d.store->snapshot();
    std::set<std::string> sel(known.begin(), known.end()), seen;
    std::vector<grouping::PartialGroupInfo> partials;
    for (const auto& r : *snap) {
        const std::string sk = short_key_of(d, r);
        if (covered.count(sk) || !seen.insert(sk).second) continue;
        const auto members = snapshot_group_members(*snap, r.id, d.grouping);
        if (members.size() <= 1) continue;
        std::size_t n = 0; for (const auto& m : members) n += sel.count(m) ? 1 : 0;
        if (n > 0 && n < members.size()) {
            grouping::PartialGroupInfo info;
            if (const auto mk = d.grouping->key_of_member(r.id)) info.key = *mk;
            else info.key = group_key_of(r);
            info.name = r.name.empty() ? info.key.save_path : r.name;
            info.gap = members.size() - n;
            partials.push_back(std::move(info));
        }
    }
    if (partials.empty()) return {};
    return GroupingModule::partial_group_reject_message(partials, std::string(verb) + "会破坏它们共享的文件(不可逆)");
}
bool decode_b64(const std::string& raw, std::vector<std::uint8_t>& out) {
    static const std::string ab = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string s;
    for (unsigned char c : raw) {
        if (std::isspace(c)) continue;
        if (ab.find(static_cast<char>(c)) == std::string::npos && c != '=') return false;
        s.push_back(static_cast<char>(c));
    }
    if (s.size() % 4 != 0) return false;
    const std::size_t pad = s.size() - s.find_last_not_of('=') - 1;
    if (pad > 2 || (pad && s.size() < 4)) return false;
    for (std::size_t i = 0; i < s.size(); ++i) if (s[i] == '=' && i + pad < s.size()) return false;
    out.clear();
    for (std::size_t i = 0; i < s.size(); i += 4) {
        std::uint32_t q = 0;
        for (std::size_t j = 0; j < 4; ++j) { q <<= 6; if (s[i + j] != '=') q |= static_cast<std::uint32_t>(ab.find(s[i + j])); }
        const std::size_t n = pad && i + 4 == s.size() ? 3 - pad : 3;
        out.push_back(static_cast<std::uint8_t>((q >> 16) & 0xff));
        if (n > 1) out.push_back(static_cast<std::uint8_t>((q >> 8) & 0xff));
        if (n > 2) out.push_back(static_cast<std::uint8_t>(q & 0xff));
    }
    return true;
}
bool decode_files(const Json& arr, Json& out, std::string& detail) {
    if (!arr.is_array() || arr.size() > kMaxAddFiles) { detail = "torrent 文件条目数超限(最多 50)"; return false; }
    std::size_t total = 0; out = Json::array();
    for (const auto& x : arr) {
        std::vector<std::uint8_t> bytes;
        if (!x.is_string() || !decode_b64(x.get<std::string>(), bytes)) { detail = "torrent 文件 base64 解码失败"; return false; }
        if (!bytes.empty()) {
            total += bytes.size();
            if (total > kMaxAddBytes) { detail = "torrent 文件总大小超限(10 MiB)"; return false; }
            out.push_back(x.get<std::string>());
        }
    }
    return true;
}
const Json* arr_of(const Json& p, const char* k) { return p.contains(k) && p.at(k).is_array() ? &p.at(k) : nullptr; }
std::vector<std::string> str_of(const Json& p, const char* k) {
    const Json* a = arr_of(p, k); std::vector<std::string> v;
    if (a) for (const auto& x : *a) if (x.is_string() && !x.get<std::string>().empty()) v.push_back(x.get<std::string>());
    return v;
}
// Bulk payload normalization + validation shared by router and command executor.
bool build_bulk(const Json& b, Json& p, std::string& detail, std::string& code) {
    std::string action, cat, loc; bool df = false, force = false, confirm = false;
    if (!string_field(b, "action", action)) { detail = "action 必须是字符串"; return false; }
    if (!bool_field(b, "delete_files", df) || !bool_field(b, "force", force) || !bool_field(b, "confirm", confirm)) {
        detail = "delete_files/force/confirm 必须是布尔值"; return false;
    }
    const Json *hs = nullptr, *keys = nullptr, *tags = nullptr;
    if (b.contains("hashes") && !list_field(b, "hashes", hs)) { detail = "hashes 必须是数组"; return false; }
    Json hs_out = Json::array();
    if (hs) for (const auto& x : *hs) {
        if (!x.is_string()) { detail = "hashes 元素必须是字符串"; return false; }
        std::string h = trim(x.get<std::string>());
        if (!h.empty()) { if (!safe_text(h)) { detail = "hashes 含换行符"; return false; } hs_out.push_back(h); }
    }
    p = {{"hashes", hs_out}, {"action", action}, {"delete_files", df}};
    if (b.contains("keys") && (!list_field(b, "keys", keys) || !keys)) { detail = "keys 必须是数组"; return false; }
    if (keys) {
        Json ks = Json::array();
        for (const auto& x : *keys) {
            if (!x.is_string() && !x.is_number()) { detail = "keys 元素必须是字符串或数字"; return false; }
            ks.push_back(x.is_string() ? x.get<std::string>() : x.dump());
        }
        if (!ks.empty()) p["keys"] = ks;
    }
    if (b.contains("tags") && (!list_field(b, "tags", tags) || !tags)) { detail = "tags 必须是数组"; return false; }
    if (tags) {
        Json ts = Json::array();
        for (const auto& x : *tags) {
            if (!x.is_string()) { detail = "tags 元素必须是字符串"; return false; }
            std::string t = trim(x.get<std::string>());
            if (!t.empty()) { if (!valid_tag_name(t)) { detail = "tags 含逗号或换行符"; return false; } ts.push_back(t); }
        }
        if (!ts.empty()) p["tags"] = ts;
    }
    if (!string_field(b, "category", cat) || !string_field(b, "location", loc)) {
        detail = "category/location 必须是字符串"; return false;
    }
    cat = trim(cat); loc = trim(loc);
    if (!safe_text(cat) || !safe_text(loc)) { detail = "分类或路径含换行符"; return false; }
    if (b.contains("category") && !b.at("category").is_null()) p["category"] = cat;
    if (force) p["force"] = true;
    for (const char* k : {"up_limit", "dl_limit"}) {
        if (!b.contains(k) || b.at(k).is_null()) continue;
        auto v = int_param(b, k);
        if (b.at(k).is_number_float() || !v) { detail = "数值字段非法"; code = "invalid_number"; return false; }
        if (*v < 0) { detail = std::string(k) + " 不能为负数(0 = 不限速)"; code = "negative_speed_limit"; return false; }
        p[k] = *v;
    }
    if (action == "limits" && !p.contains("up_limit") && !p.contains("dl_limit")) {
        detail = "批量限速至少提供 up_limit / dl_limit 一项(留空 = 不修改)"; return false;
    }
    if (action == "location") {
        if (loc.empty()) { detail = "批量移动必须提供非空 location"; code = "missing_location"; return false; }
        p["location"] = loc; if (confirm) p["confirm"] = true;
    } else if (!loc.empty()) p["location"] = loc;
    return true;
}
// ---- Route handlers ----
contracts::HttpResponse h_group(const contracts::HttpRequest& r, const WebRouteDeps& d, const char* cmd, bool with_files) {
    Json b; contracts::HttpResponse e; if (!begin_body(r, b, e)) return e;
    if (r.path_params.empty()) return bad("缺少分组标识", "invalid_group_key");
    std::string k = r.path_params.front(), c, m;
    if (!resolve_key(d, k, c, m)) return key_error(c, m);
    bool df = false; if (with_files && !bool_field(b, "delete_files", df)) return bad("delete_files 必须是布尔值");
    Json p = {{"key", k}}; if (with_files) p["delete_files"] = df; return dispatch_web_write(d, cmd, p);
}
// Single-hash routes share hash existence + payload forwarding; command executor owns field validation.
contracts::HttpResponse h_hash_cmd(const contracts::HttpRequest& r, const WebRouteDeps& d, const char* cmd) {
    std::string h; Json b; contracts::HttpResponse e;
    if (!begin_hash(r, d, h, b, e)) return e;
    b["hash"] = h; return dispatch_web_write(d, cmd, b);
}
contracts::HttpResponse h_bulk(const contracts::HttpRequest& r, const WebRouteDeps& d) {
    Json b; contracts::HttpResponse e; if (!begin_body(r, b, e)) return e;
    return dispatch_web_write(d, "bulk_torrents", b);
}
contracts::HttpResponse h_add(const contracts::HttpRequest& r, const WebRouteDeps& d) {
    Json b; contracts::HttpResponse e; if (!begin_body(r, b, e)) return e;
    const Json* fa = nullptr; Json files = Json::array(); std::string detail;
    if (!list_param(b, "files_b64", "torrent 文件", fa, e)) return e;
    if (fa && !decode_files(*fa, files, detail)) return bad(detail, "invalid_files_b64");
    auto urls = str_list(b, "urls", "url", true, e), tags = str_list(b, "tags", "标签", true, e, true);
    if (e.status >= 400) return e;
    for (const auto& u : urls) if (!valid_url(u)) return bad("urls 仅允许 magnet:/http(s): 且不得含换行", "invalid_url");
    if (files.empty() && urls.empty()) return bad("未提供 .torrent 文件或 magnet/URL", "missing_torrent");
    std::string sp, cat; bool paused = false, skip = false, seq = false, first = false, tmm = false;
    if (!string_field(b, "save_path", sp) || !string_field(b, "category", cat) ||
        !bool_field(b, "paused", paused) || !bool_field(b, "skip_checking", skip) || !bool_field(b, "sequential", seq) ||
        !bool_field(b, "first_last_piece_prio", first) || !bool_field(b, "auto_tmm", tmm)) return bad("添加种子选项类型非法");
    if (!safe_text(trim(sp)) || !safe_text(trim(cat))) return bad("保存路径或分类含换行符", "invalid_separator");
    return dispatch_web_write(d, "add_torrents",
        {{"files", files}, {"urls", urls}, {"save_path", trim(sp)}, {"category", trim(cat)}, {"tags", tags},
         {"paused", paused}, {"skip_checking", skip}, {"sequential", seq}, {"first_last_piece_prio", first}, {"auto_tmm", tmm}});
}
bool rel_begin(const contracts::HttpRequest& r, const WebRouteDeps& d, Json& b, contracts::HttpResponse& e) {
    return rel_http(d, e) && begin_body(r, b, e);
}
contracts::HttpResponse h_rel_precheck(const contracts::HttpRequest& r, const WebRouteDeps& d) {
    Json b; contracts::HttpResponse e; if (!rel_begin(r, d, b, e)) return e;
    auto hashes = str_list(b, "hashes", "hash", false, e); std::string loc;
    if (e.status >= 400 || !string_field(b, "location", loc)) return e.status >= 400 ? e : bad("location 必须是字符串");
    if (hashes.empty()) return bad("未提供任何 hash(预检目标不能为空)", "missing_hashes");
    loc = trim(loc); if (loc.empty()) return bad("未提供目标位置(location 不能为空)", "missing_location");
    if (!safe_text(loc)) return bad("location 含换行符", "invalid_separator");
    return dispatch_web_write(d, "relocate_precheck", {{"hashes", hashes}, {"location", loc}});
}
contracts::HttpResponse h_rel_add(const contracts::HttpRequest& r, const WebRouteDeps& d) {
    Json b; contracts::HttpResponse e; if (!rel_begin(r, d, b, e)) return e;
    std::string sp, name;
    if (!string_field(b, "save_path", sp) || !string_field(b, "name", name)) return bad("save_path 与 name 必须是字符串");
    sp = trim(sp); name = trim(name);
    if (sp.empty() || name.empty()) return bad("save_path 与 name 均不能为空", "missing_field");
    if (!safe_text(sp) || !safe_text(name)) return bad("save_path 与 name 不得含换行符", "invalid_separator");
    return dispatch_web_write(d, "relocate_precheck_add", {{"save_path", sp}, {"name", name}});
}
contracts::HttpResponse h_rel_cancel(const contracts::HttpRequest& r, const WebRouteDeps& d) {
    Json b; contracts::HttpResponse e; if (!rel_begin(r, d, b, e)) return e;
    std::string job; bool confirm = false;
    if (!string_field(b, "job_id", job) || !bool_field(b, "confirm", confirm)) return bad("job_id 必须是字符串且 confirm 必须是布尔值");
    job = trim(job); if (job.empty()) return bad("未提供 job_id(撤销目标不能为空)", "missing_job_id");
    if (!safe_text(job)) return bad("job_id 含换行符", "invalid_separator");
    return dispatch_web_write(d, "relocate_cancel", {{"job_id", job}, {"confirm", confirm}});
}
contracts::HttpResponse h_rel_clear(const contracts::HttpRequest& r, const WebRouteDeps& d) {
    Json b; contracts::HttpResponse e; if (!rel_begin(r, d, b, e)) return e;
    bool confirm = false; if (!bool_field(b, "confirm", confirm)) return bad("confirm 必须是布尔值");
    if (!confirm) return route_json_response(200, {{"cls", "confirm"}, {"note", kNote}});
    return dispatch_web_write(d, "relocate_clear_history", {{"confirm", true}});
}
// ---- Relocate chain executors (S2) ----
const char* relocate_cls(relocate::RelocateVerdict v) {
    switch (v) {
        case relocate::RelocateVerdict::Ok: return "ok";
        case relocate::RelocateVerdict::Confirm: return "confirm";
        case relocate::RelocateVerdict::Blocked: return "blocked";
    }
    return "blocked";
}
Json relocate_reasons_json(const std::vector<relocate::RelocateReason>& reasons) {
    Json out = Json::array();
    for (const auto& r : reasons)
        out.push_back({{"gate", r.gate}, {"cls", relocate_cls(r.cls)}, {"text", r.text}});
    return out;
}
WebCommandProcessResult relocate_precheck_cmd(const Json& p, const WebRouteDeps& d) {
    WebCommandProcessResult o;
    try {
    if (!d.relocate) { set_error(o, 503, "relocate_unavailable", "迁移模块未接线"); return o; }
    auto hashes = str_of(p, "hashes");
    std::string loc;
    if (!string_field(p, "location", loc)) return domain_validation_error("location 必须是字符串", "invalid_payload");
    loc = trim(loc);
    if (hashes.empty()) return domain_validation_error("未提供任何 hash(预检目标不能为空)", "missing_hashes");
    if (loc.empty()) return domain_validation_error("未提供目标位置(location 不能为空)", "missing_location");
    const auto snap = d.store ? d.store->snapshot() : nullptr;
    Json results = Json::array();
    Json summary = Json{{"ok", 0}, {"confirm", 0}, {"blocked", 0}};
    for (const auto& h : hashes) {
        if (!snap || !snap->find(h)) {
            Json reasons = Json::array();
            reasons.push_back({{"gate", "gone"}, {"cls", "blocked"}, {"text", "种子已不在客户端: " + h}});
            results.push_back({{"hash", h}, {"cls", "blocked"}, {"reasons", reasons}, {"notes", Json::array()}});
            summary["blocked"] = summary["blocked"].get<int>() + 1;
            continue;
        }
        relocate::RelocateRequest req;
        req.hashes = {h}; req.target = loc; req.dry_run = true;
        const auto plan = d.relocate->precheck(req);
        Json item = Json::object();
        item["hash"] = h;
        const std::string cls = relocate_cls(plan.verdict);
        item["cls"] = cls;
        item["reasons"] = relocate_reasons_json(plan.reasons);
        Json notes = Json::array();
        for (const auto& n : plan.notes) notes.push_back(n);
        item["notes"] = notes;
        item["needs_confirm"] = plan.needs_confirm;
        item["already_at_target"] = plan.already_at_target;
        item["partial_group"] = plan.partial_group;
        item["source"] = plan.source;
        item["target"] = plan.target;
        // 计划面可得的定位字段: hashes/mover/save_path(=source)/form; 种子名称不在 plan 内, 本片不带出。
        item["hashes"] = plan.hashes;
        item["mover"] = plan.mover;
        item["save_path"] = plan.source;
        item["form"] = relocate::RelocateModule::form_name(plan.form);
        results.push_back(std::move(item));
        summary[cls] = summary[cls].get<int>() + 1;
    }
    o.result["truth"] = Json{{"results", results}, {"summary", summary}};
    return o;
    } catch (const std::exception& e) {
        set_error(o, 500, "relocate_precheck_failed", contracts::ErrorEventRing::sanitize(e.what()));
        return o;
    }
}
WebCommandProcessResult relocate_cancel_cmd(const Json& p, const WebRouteDeps& d) {
    WebCommandProcessResult o;
    std::string job; bool confirm = false;
    if (!string_field(p, "job_id", job) || !bool_field(p, "confirm", confirm))
        return domain_validation_error("job_id 必须是字符串且 confirm 必须是布尔值", "invalid_payload");
    job = trim(job);
    if (job.empty()) return domain_validation_error("未提供 job_id(撤销目标不能为空)", "missing_job_id");
    if (!confirm) {
        o.result["truth"] = {{"cls", "confirm"}, {"job_id", job}, {"phase", ""},
            {"guide", "撤销迁移将停止迁移、清理任务账并删除已建链接; 数据与下载器路径一律不动(零 setLocation 不搬回), 半途缺件由下载器补下。"}};
        return o;
    }
    if (!d.relocate) { set_error(o, 503, "relocate_unavailable", "迁移模块未接线"); return o; }
    const auto out = d.relocate->cancel_job(job, true);
    if (out.ok) {
        o.result["truth"] = {{"cls", out.code}, {"job_id", out.job_id}, {"phase", ""}, {"guide", out.message}};
        return o;
    }
    int status = out.code == "job_not_found" ? 404 : 400;
    set_error(o, status, out.code, out.message.empty() ? "撤销迁移失败" : out.message);
    o.result["truth"] = {{"cls", "blocked"}, {"job_id", job}};
    return o;
}
WebCommandProcessResult relocate_clear_cmd(const Json& p, const WebRouteDeps& d) {
    WebCommandProcessResult o;
    bool confirm = false;
    if (!bool_field(p, "confirm", confirm)) return domain_validation_error("confirm 必须是布尔值", "invalid_payload");
    if (!confirm) { o.result["truth"] = {{"cls", "confirm"}, {"note", kNote}}; return o; }
    if (!d.relocate) { set_error(o, 503, "relocate_unavailable", "迁移模块未接线"); return o; }
    const std::size_t cleared = d.relocate->history().size();
    const std::size_t remaining = d.relocate->active_jobs().size();
    d.relocate->clear_history();
    o.result["truth"] = {{"cls", "cleared"}, {"cleared", static_cast<int>(cleared)},
        {"remaining", static_cast<int>(remaining)}, {"note", kNote}};
    return o;
}
WebCommandProcessResult relocate_precheck_add_cmd(const Json& p, const WebRouteDeps& d) {
    WebCommandProcessResult o;
    std::string sp, name;
    if (!string_field(p, "save_path", sp) || !string_field(p, "name", name))
        return domain_validation_error("save_path 与 name 必须是字符串", "invalid_payload");
    sp = trim(sp); name = trim(name);
    if (sp.empty() || name.empty()) return domain_validation_error("save_path 与 name 均不能为空", "missing_field");
    Json reasons = Json::array();
    Json notes = Json::array();
    std::string cls = "ok";
    std::string requested = sp;
    Json actual = nullptr;
    Json volume_free = nullptr;
    if (!d.relocate) {
        cls = "blocked";
        reasons.push_back({{"gate", "unavailable"}, {"cls", "blocked"}, {"text", "迁移模块未接线"}});
    } else {
        const auto result = d.relocate->precheck_add(sp, name);
        cls = result.cls;
        requested = result.requested_path;
        for (const auto& r : result.reasons)
            reasons.push_back({{"gate", r.gate}, {"cls", r.cls}, {"text", r.text}});
        for (const auto& n : result.notes) notes.push_back(n);
        if (result.actual_path) actual = Json(*result.actual_path);
        if (result.volume_free) volume_free = Json(*result.volume_free);
    }
    o.result["truth"] = {{"cls", cls}, {"requested_path", requested}, {"actual_path", actual},
        {"volume_free", volume_free}, {"reasons", reasons}, {"notes", notes}};
    // blocked 也走 200 + truth.reasons(对齐 Python precheck_add 与 skip_check_precheck), 不在路由层回 400。
    return o;
}

// ---- Domain command executors ----
WebCommandProcessResult run_bulk(const Json& p, const WebRouteDeps& d) {
    WebCommandProcessResult o; std::string detail, code = "invalid_payload";
    if (!build_bulk(p, o.result, detail, code)) return domain_validation_error(detail, code);
    Json payload = o.result; o.result = Json::object();
    const std::string action = payload.at("action").get<std::string>();
    static const std::set<std::string> kActions = {"pause", "resume", "recheck", "skip_check", "delete",
                                                  "add_tags", "remove_tags", "set_category", "limits", "location"};
    if (!kActions.count(action)) return domain_validation_error("未知批量动作: " + action, "invalid_action");
    const auto cfg = current_config(d);
    if (action == "skip_check" && (!cfg || !cfg->web.skip_check_menu)) {
        set_error(o, 403, "skip_check_menu_disabled", kSkipGate); return o;
    }
    const auto hashes = str_of(payload, "hashes"), keys = str_of(payload, "keys"), tags = str_of(payload, "tags");
    if (hashes.empty() && keys.empty()) return domain_validation_error("未提供任何 hash 或组", "missing_targets");
    if ((action == "add_tags" || action == "remove_tags") && tags.empty()) return domain_validation_error("未提供标签", "missing_tags");
    if (action == "set_category" && !payload.contains("category")) return domain_validation_error("未提供分类(空串=清除分类)", "missing_category");
    auto up = payload.contains("up_limit") ? int_param(payload, "up_limit") : std::nullopt;
    auto dl = payload.contains("dl_limit") ? int_param(payload, "dl_limit") : std::nullopt;
    bool df = payload.value("delete_files", false), confirm = payload.value("confirm", false);
    std::string loc = payload.value("location", std::string());
    const auto snap = d.store->snapshot();
    std::vector<std::string> known; std::set<std::string> seen, covered;
    std::size_t missing = 0, missing_groups = 0;
    for (const auto& h : hashes) {
        if (!snap->find(h)) ++missing;
        else if (seen.insert(h).second) known.push_back(h);
    }
    for (const auto& k : keys) {
        std::string c, m; if (!resolve_key(d, k, c, m)) { set_error(o, err_status(c), m, c); return o; }
        covered.insert(k); const auto members = expand_key(d, k);
        if (members.empty()) { ++missing_groups; continue; }
        for (const auto& x : members) if (seen.insert(x).second) known.push_back(x);
    }
    if (action == "recheck" || action == "skip_check") {
        if (!d.ops) { set_error(o, 503, "ops_unavailable", "ops 跳检/校验模块未接线"); return o; }
        Json truth; truth["missing"] = missing; truth["missing_groups"] = missing_groups;
        if (action == "recheck") {
            std::size_t ok = 0, skipped = 0, failed = 0;
            Json fail_reasons = Json::array();
            for (const auto& h : known) {
                const auto rec = snap->find(h);
                if (!rec) continue;  // 缺失已计入 missing
                const auto permit = d.ops->request_recheck("web", h, 300.0);
                switch (permit.decision) {
                    case ops::RecheckDecision::SkippedInFlight:
                    case ops::RecheckDecision::SkippedChecking:
                        ++skipped;
                        continue;
                    case ops::RecheckDecision::Blocked:
                        ++failed;
                        fail_reasons.push_back(permit.reason);
                        continue;
                    case ops::RecheckDecision::Allowed:
                        break;
                }
                try { d.qb->recheck({h}); ++ok; }
                catch (const std::exception& e) {
                    ++failed;
                    fail_reasons.push_back(contracts::ErrorEventRing::sanitize(e.what()));
                }
                d.ops->release_recheck(h);
            }
            truth["fail_reasons"] = std::move(fail_reasons);
            truth["ok"] = ok; truth["skipped"] = skipped; truth["failed"] = failed;
            if (failed || skipped || missing || missing_groups) {
                set_error(o, 400, "bulk_recheck_partial",
                          "批量 recheck: 成功 " + std::to_string(ok) + ", 跳过 " + std::to_string(skipped) +
                          ", 失败 " + std::to_string(failed) + ", 缺失 " + std::to_string(missing));
            }
            o.result["truth"] = std::move(truth);
            return o;
        }
        const bool force = payload.value("force", false);
        std::size_t submitted = 0, skipped = 0, failed = 0;
        std::vector<std::string> submitted_hashes;
        for (const auto& h : known) {
            ops::SkipCheckRequest req; req.source = "web"; req.force = force;
            const auto out = d.ops->submit_skip(h, req);
            if (out.ok) { ++submitted; submitted_hashes.push_back(h); }
            else if (out.skipped) ++skipped;   // 在途/忙/已移除: 拒绝桶
            else ++failed;                     // 闸门拒绝/提交错误: 失败桶
        }
        // 登记批量聚合: 各 job 终态由主循环推进后在 ops 侧归桶(对齐 Python on_done)。
        std::string bulk_id;
        if (!submitted_hashes.empty()) bulk_id = d.ops->register_skip_bulk(submitted_hashes);
        // 本片只走到异步提交(前置 + 建 job, 毫秒级); 相位终态由主循环推进后落 results_/bulk 聚合。
        truth["submit_phase_only"] = true;
        truth["submitted"] = submitted; truth["skipped"] = skipped; truth["failed"] = failed;
        if (!bulk_id.empty()) truth["bulk_id"] = bulk_id;
        if (failed || skipped || missing || missing_groups) {
            set_error(o, 400, "bulk_skip_check_partial",
                      "批量跳检: 受理 " + std::to_string(submitted) + ", 拒绝 " + std::to_string(skipped) +
                      ", 失败 " + std::to_string(failed) + ", 缺失 " + std::to_string(missing));
        }
        o.result["truth"] = std::move(truth);
        return o;
    }
    if (action == "location" && cfg && cfg->relocate.enabled) {
        if (!d.relocate) { set_error(o, 503, "relocate_unavailable", "迁移模块未接线"); return o; }
        // 缺失种子/组按与其它 bulk 动作同一契约回 400, 不静默过滤。
        if (missing || missing_groups) {
            std::string msg;
            if (missing) msg = std::to_string(missing) + "/" + std::to_string(hashes.size()) + " 个种子不存在或已被删除";
            if (missing_groups) { if (!msg.empty()) msg += "; "; msg += std::to_string(missing_groups) + "/" + std::to_string(keys.size()) + " 个组不存在或成员为空"; }
            set_error(o, 400, "missing_targets", msg);
            o.result["truth"] = {{"missing", missing}, {"missing_groups", missing_groups}};
            return o;
        }
        relocate::RelocateRequest req;
        req.hashes = known; req.target = loc; req.confirm = confirm;
        const auto out = d.relocate->execute(req);
        if (out.ok) {
            o.result["truth"] = {{"job_id", out.job_id}, {"status", out.status}, {"message", out.message}};
            return o;
        }
        // 执行期失败(move_failed/set_location_failed)归 502; 前置闸门拒绝码维持 400; 端口缺接 503。
        int status = 400;
        if (out.code == "port_missing") status = 503;
        else if (out.code == "move_failed" || out.code == "set_location_failed") status = 502;
        set_error(o, status, out.code, out.message);
        o.result["truth"] = {{"status", out.status}};
        return o;
    }
    if ((action == "delete" && df) || action == "location") {
        std::string gate = partial_group(d, known, covered, action == "delete" ? "删除文件" : "移动");
        if (gate == "write_gate_unavailable") { set_error(o, 503, "write_gate_unavailable", "部分组文件删除闸门未接线"); return o; }
        if (!gate.empty() && !(action == "location" && confirm)) { set_error(o, 400, "partial_group", gate); return o; }
    }
    if (!known.empty()) {
        // 停/起是自有写待回流登记表关注的状态轴: 经写动作端口(生产根挂 RecordingWrites
        // 装饰器)下发, 登记进 own-write 表; 其余批量写动作同样走写动作装饰层, 仅 receipt.ok()
        // 才落库/登记, 失败按 502 qb_command_failed 收口, 不误报成功。
        if (action == "pause" || action == "resume") {
            if (d.writes) {
                const auto receipt = action == "pause"
                    ? d.writes->pause_torrents(known, false)
                    : d.writes->resume_torrents(known, false);
                if (!receipt.ok()) {
                    // WriteActions 内部把 qB 错误收成 receipt.error 不外抛: 此处按直连抛错路径
                    // 同一语义回 502 qb_command_failed, 避免停/起失败仍误报成功。
                    set_error(o, 502, "qb_command_failed",
                              contracts::ErrorEventRing::sanitize(receipt.detail));
                    return o;
                }
            } else {
                if (action == "pause") d.qb->pause_torrents(known);
                else d.qb->resume_torrents(known);
            }
        } else if (d.writes && (action == "add_tags" || action == "remove_tags" ||
                                action == "set_category" || action == "limits" ||
                                action == "location")) {
            contracts::WriteReceipt receipt;
            if (action == "add_tags") {
                receipt = d.writes->add_tags(known, tags, false);
            } else if (action == "remove_tags") {
                receipt = d.writes->remove_tags(known, tags, false);
            } else if (action == "set_category") {
                receipt = d.writes->set_category(known, payload.value("category", std::string()), false);
            } else if (action == "limits") {
                const bool have_up = up && *up >= 0;
                const bool have_dl = dl && *dl >= 0;
                contracts::WriteReceipt up_receipt, dl_receipt;
                if (have_up) up_receipt = d.writes->set_upload_limit(known, *up, false);
                if (have_dl) dl_receipt = d.writes->set_download_limit(known, *dl, false);
                if (have_up && have_dl) {
                    receipt = up_receipt.ok() ? dl_receipt : up_receipt;
                    // 双限都失败: detail 合并两侧原因, 不只留下行侧。
                    if (!up_receipt.ok() && !dl_receipt.ok()) {
                        receipt.status = "error";
                        receipt.detail = up_receipt.detail + " | " + dl_receipt.detail;
                    }
                } else if (have_up) {
                    receipt = up_receipt;
                } else if (have_dl) {
                    receipt = dl_receipt;
                } else {
                    receipt.status = "ok";  // 两限都未给值: noop
                }
            } else if (action == "location") {
                receipt = d.writes->set_location(known, loc, false);
            }
            if (!receipt.ok()) {
                set_error(o, 502, "qb_command_failed",
                          contracts::ErrorEventRing::sanitize(receipt.detail));
                return o;
            }
        } else if (action == "delete") {
            // 删除先经迁移守卫展开在途 job 成员(对齐 Python anchor 补删), 再走写动作端口;
            // receipt 非 ok 按 502 收口; writes 未接线回退直连 qB(fail-open, 同停/起兜底)。
            std::vector<std::string> targets = known;
            if (d.relocate) targets = d.relocate->expand_delete_hashes(targets, df);
            contracts::WriteReceipt receipt;
            if (d.writes) receipt = d.writes->delete_torrents(targets, df, false);
            else {
                d.qb->delete_torrents(targets, df);
                receipt.status = "ok";
            }
            if (!receipt.ok()) {
                set_error(o, 502, "qb_command_failed",
                          contracts::ErrorEventRing::sanitize(receipt.detail));
                return o;
            }
        } else if (action == "add_tags") {
            d.qb->add_tags(known, tags);
        } else if (action == "remove_tags") {
            d.qb->remove_tags(known, tags);
        } else if (action == "set_category") {
            d.qb->set_category(known, payload.value("category", std::string()));
        } else if (action == "limits") {
            if (up && *up >= 0) d.qb->set_upload_limit(known, *up);
            if (dl && *dl >= 0) d.qb->set_download_limit(known, *dl);
        } else if (action == "location") {
            d.qb->set_location(known, loc);
        }
    }
    if (missing || missing_groups) {
        std::string msg;
        if (missing) msg = std::to_string(missing) + "/" + std::to_string(hashes.size()) + " 个种子不存在或已被删除";
        if (missing_groups) { if (!msg.empty()) msg += "; "; msg += std::to_string(missing_groups) + "/" + std::to_string(keys.size()) + " 个组不存在或成员为空"; }
        set_error(o, 400, "missing_targets", msg);
        o.result["truth"] = {{"deleted", known.size()}, {"missing", missing}, {"missing_groups", missing_groups}};
    }
    return o;
}
WebCommandProcessResult run_add(const Json& p, const WebRouteDeps& d) {
    Json files; std::string detail;
    if (p.contains("files") && !decode_files(p.at("files"), files, detail)) return domain_validation_error(detail, "invalid_files_b64");
    const auto urls = str_of(p, "urls");
    if (files.empty() && urls.empty()) return domain_validation_error("未提供 .torrent 文件或 magnet/URL", "missing_torrent");
    for (const auto& u : urls) if (!valid_url(u)) return domain_validation_error("urls 仅允许 magnet:/http(s): 且不得含换行", "invalid_url");
    bool paused = false, skip = false, seq = false, first = false, tmm = false;
    if (!bool_field(p, "paused", paused) || !bool_field(p, "skip_checking", skip) ||
        !bool_field(p, "sequential", seq) || !bool_field(p, "first_last_piece_prio", first) ||
        !bool_field(p, "auto_tmm", tmm)) return domain_validation_error("添加种子选项类型非法", "invalid_payload");
    std::string sp, cat;
    if (!string_field(p, "save_path", sp) || !string_field(p, "category", cat)) return domain_validation_error("添加种子选项类型非法", "invalid_payload");
    sp = trim(sp); cat = trim(cat);
    if (!safe_text(sp) || !safe_text(cat)) return domain_validation_error("保存路径或分类含换行符", "invalid_separator");
    std::map<std::string, std::string> form = {{"paused", paused ? "true" : "false"}, {"stopped", paused ? "true" : "false"},
        {"autoTMM", tmm ? "true" : "false"}, {"sequentialDownload", seq ? "true" : "false"}, {"firstLastPiecePrio", first ? "true" : "false"}};
    if (!sp.empty()) form["savepath"] = sp;
    if (!cat.empty()) form["category"] = cat;
    if (p.contains("tags")) {
        const Json* a = nullptr;
        if (!list_field(p, "tags", a) || !a) return domain_validation_error("tags 必须是数组", "invalid_payload");
        std::string joined;
        for (const auto& x : *a) {
            if (!x.is_string()) return domain_validation_error("tags 元素必须是字符串", "invalid_payload");
            std::string t = trim(x.get<std::string>()); if (t.empty()) continue;
            if (!valid_tag_name(t)) return domain_validation_error("tags 含逗号或换行符", "invalid_separator");
            joined += (joined.empty() ? "" : ",") + t;
        }
        if (!joined.empty()) form["tags"] = joined;
    }
    if (!urls.empty()) {
        std::string joined; for (const auto& u : urls) joined += (joined.empty() ? "" : "\n") + u;
        form["urls"] = joined; d.qb->add_torrent_file({}, form, skip);
    }
    for (const auto& b64 : files) {
        std::vector<std::uint8_t> bytes;
        if (!decode_b64(b64, bytes) || bytes.empty()) return domain_validation_error("torrent 文件 base64 解码失败", "invalid_base64");
        d.qb->add_torrent_file(bytes, form, skip);
    }
    return {};
}
}  // namespace

const std::set<std::string>& torrent_bulk_command_names() {
    static const std::set<std::string> names = {"add_trackers", "remove_tracker", "set_file_priority", "rename_fs",
        "bulk_torrents", "add_torrents", "relocate_precheck", "relocate_precheck_add", "relocate_cancel", "relocate_clear_history",
        "pause_group", "resume_group", "reannounce_group", "delete_group"};
    return names;
}
WebCommandProcessResult execute_torrent_bulk_command(const contracts::WebCommand& cmd, const WebRouteDeps& d) {
    WebCommandProcessResult o; const auto& type = cmd.type; const auto& p = cmd.payload;
    static const std::set<std::string> kRel = {"relocate_precheck", "relocate_precheck_add", "relocate_cancel", "relocate_clear_history"};
    if (!torrent_bulk_command_names().count(type))
        return domain_validation_error("暂不支持的 Web 命令类型: " + type, "unsupported_command");
    if (!p.is_object()) return domain_validation_error("payload 必须是 JSON 对象", "invalid_payload");
    if (kRel.count(type)) {
        if (!rel_cmd(d, o)) return o;
        if (type == "relocate_precheck") return relocate_precheck_cmd(p, d);
        if (type == "relocate_cancel") return relocate_cancel_cmd(p, d);
        if (type == "relocate_clear_history") return relocate_clear_cmd(p, d);
        if (type == "relocate_precheck_add") return relocate_precheck_add_cmd(p, d);
    }
    if (!d.qb || !d.store) { set_error(o, 503, "qb_unavailable", "qB 未连接"); return o; }
    try {
        if (type == "bulk_torrents") {
            auto outcome = run_bulk(p, d);
            // 登记 bulk_id ↔ cmd_id 映射: 主循环钩子轮询 ops 批量聚合, 落定后回写本命令回执。
            if (d.skip_bulk_tracker) {
                const auto& truth = outcome.result.value("truth", Json::object());
                if (truth.is_object() && truth.contains("bulk_id")) {
                    d.skip_bulk_tracker->attach(truth.at("bulk_id").get<std::string>(), cmd.id);
                }
            }
            return outcome;
        }
        if (type == "add_torrents") return run_add(p, d);
        if (type.find("_group") != std::string::npos) {
            std::string k; if (!string_field(p, "key", k)) return domain_validation_error("参数类型非法", "invalid_payload");
            std::string c, m; if (!resolve_key(d, k, c, m)) { set_error(o, err_status(c), m, c); return o; }
            auto members = expand_key(d, k);
            if (members.empty()) return domain_validation_error("分组已变更, 请刷新页面", "group_not_found");
            bool df = false;
            if (type == "delete_group" && !bool_field(p, "delete_files", df)) return domain_validation_error("delete_files 必须是布尔值", "invalid_payload");
            if (type == "pause_group") d.qb->pause_torrents(members);
            else if (type == "resume_group") d.qb->resume_torrents(members);
            else if (type == "reannounce_group") d.qb->reannounce(members);
            else {
                // 整组删除: 守卫展开在途成员后走写动作端口; receipt 失败 502。
                std::vector<std::string> targets = members;
                if (d.relocate) targets = d.relocate->expand_delete_hashes(targets, df);
                contracts::WriteReceipt receipt;
                if (d.writes) receipt = d.writes->delete_torrents(targets, df, false);
                else {
                    d.qb->delete_torrents(targets, df);
                    receipt.status = "ok";
                }
                if (!receipt.ok()) {
                    set_error(o, 502, "qb_command_failed",
                              contracts::ErrorEventRing::sanitize(receipt.detail));
                    return o;
                }
            }
            if (type == "delete_group") o.result["delete_files"] = df;
            return o;
        }
        std::string h; if (!string_field(p, "hash", h) || h.empty()) return domain_validation_error("缺少种子哈希参数", "missing_hash");
        if (!d.store->find(h)) { set_error(o, 404, "torrent_not_found", "种子不存在或已被删除"); return o; }
        if (type == "add_trackers") {
            const Json* a = arr_of(p, "urls"); std::vector<std::string> urls;
            if (a) for (const auto& x : *a) {
                if (!x.is_string()) return domain_validation_error("urls 元素必须是字符串", "invalid_payload");
                if (!x.get<std::string>().empty()) urls.push_back(x.get<std::string>());
            }
            if (urls.empty()) return domain_validation_error("urls 不能为空", "missing_urls");
            for (const auto& u : urls) if (!safe_text(u)) return domain_validation_error("urls 含换行符", "invalid_separator");
            d.qb->add_trackers(h, urls);
        } else if (type == "remove_tracker") {
            std::string url;
            if (!string_field(p, "url", url) || url.empty()) return domain_validation_error("url 不能为空", "missing_url");
            if (!safe_text(url)) return domain_validation_error("url 含换行符", "invalid_separator");
            static const char* kVirt[] = {"**", "[DHT]", "[PeX]", "[LSD]"};
            std::vector<std::string> hits;
            for (const auto& t : d.qb->torrents_trackers(h)) {
                bool skip = false; for (const char* v : kVirt) if (t.url.rfind(v, 0) == 0) { skip = true; break; }
                if (!skip && mask_tracker_url(t.url) == url) hits.push_back(t.url);
            }
            if (hits.size() != 1) return domain_validation_error("未找到该 tracker，请刷新后重试", "tracker_not_found");
            d.qb->remove_trackers(h, hits);
        } else if (type == "set_file_priority") {
            const Json* a = arr_of(p, "indices"); if (!a) return domain_validation_error("indices 必须是数组", "invalid_payload");
            std::vector<int> idx;
            for (const auto& x : *a) {
                auto v = json_int_param(x);
                if (!v || *v < 0 || *v > std::numeric_limits<int>::max()) return domain_validation_error("indices 必须是非负整数", "invalid_number");
                idx.push_back(static_cast<int>(*v));
            }
            auto prio = int_param(p, "priority");
            if (!prio || (*prio != 0 && *prio != 1 && *prio != 6 && *prio != 7)) return domain_validation_error("非法文件优先级(可选 0/1/6/7)", "invalid_priority");
            if (idx.empty()) return domain_validation_error("indices 不能为空", "missing_indices");
            d.qb->file_priority(h, idx, static_cast<int>(*prio));
        } else if (type == "rename_fs") {
            std::string oldp, newp; bool folder = false;
            if (!string_field(p, "old_path", oldp) || !string_field(p, "new_path", newp) || !bool_field(p, "is_folder", folder)) return domain_validation_error("参数类型非法", "invalid_payload");
            if (oldp.empty() || newp.empty()) return domain_validation_error("old_path/new_path 均不能为空", "missing_field");
            if (!safe_text(oldp) || !safe_text(newp)) return domain_validation_error("old_path/new_path 含换行符", "invalid_separator");
            if (!d.grouping) { set_error(o, 503, "write_gate_unavailable", "部分组重命名闸门未接线"); return o; }
            if (snapshot_group_members(*d.store->snapshot(), h, d.grouping).size() > 1) return domain_validation_error("辅种组共享文件/文件夹不支持重命名(不可逆)", "partial_group");
            if (folder) d.qb->rename_folder(h, oldp, newp); else d.qb->rename_file(h, oldp, newp);
        }
    } catch (const std::exception& e) {
        set_error(o, 502, "qb_command_failed", contracts::ErrorEventRing::sanitize(e.what()));
    } catch (...) { set_error(o, 502, "qb_command_failed", "qB command failed"); }
    return o;
}
void register_torrent_bulk_routes(WebRouteDispatcher& disp) {
    disp.add("POST", "/api/torrents/bulk", h_bulk);
    disp.add("POST", "/api/torrents/add", h_add);
    disp.add("POST", "/api/torrents/relocate/precheck", h_rel_precheck);
    disp.add("POST", "/api/relocate/precheck-add", h_rel_add);
    disp.add("POST", "/api/relocate/cancel", h_rel_cancel);
    disp.add("POST", "/api/relocate/history/clear", h_rel_clear);
    for (const auto& [path, cmd] : std::vector<std::pair<const char*, const char*>>{
             {R"(/api/torrents/([^/]+)/trackers/add)", "add_trackers"}, {R"(/api/torrents/([^/]+)/trackers/remove)", "remove_tracker"},
             {R"(/api/torrents/([^/]+)/files/priority)", "set_file_priority"}, {R"(/api/torrents/([^/]+)/rename-fs)", "rename_fs"}})
        disp.add("POST", path, [cmd](const auto& r, const auto& d) { return h_hash_cmd(r, d, cmd); }, true);
    for (const auto& [a, c, f] : std::vector<std::tuple<const char*, const char*, bool>>{
             {"pause", "pause_group", false}, {"resume", "resume_group", false}, {"reannounce", "reannounce_group", false}, {"delete", "delete_group", true}})
        disp.add("POST", std::string(R"(/api/groups/([^/]+)/)") + a, [c, f](const auto& r, const auto& d) { return h_group(r, d, c, f); }, true);
}
}  // namespace auto_qb::app
