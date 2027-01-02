#include "web_routes.hpp"
#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <memory>
#include <regex>
#include <set>
#include <sstream>
#include <system_error>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#else
#include <signal.h>
#endif
#include "auto_qb/contracts/error_event_ring.hpp"
#include "auto_qb/grouping/module.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/webui/module.hpp"

namespace auto_qb::app {
namespace {
using Json = contracts::WebJson;
namespace fs = std::filesystem;
constexpr const char* kRelGate = "整组迁移未启用(配置键 relocate.enabled)";
constexpr const char* kFinalNote = "将向 qB 下达关闭指令: qB 退出后, 回收 daemon 会在下线窗口改写成员 fastresume 指向新位置; 改写完成后需要你手动重启 qB。期间该组不可用。";
constexpr const char* kOpen501 = "容器环境不支持打开文件夹(无桌面会话与文件管理器), 请使用「复制路径」";
constexpr const char* kKeysShape = "快捷键配置结构不符: 需要 {schema_version: 1, template: 非空串, overrides: {action_id: 归一化串或空串}}";
const std::regex kHashRe("[0-9a-fA-F]{40}|[0-9a-fA-F]{64}"), kKeyRe("^(Ctrl\\+)?(Alt\\+)?(Shift\\+)?(Meta\\+)?[A-Z][A-Za-z0-9]*$"),
    kFastRe("^([0-9a-fA-F]{40})\\.fastresume$"), kShortRe("^[0-9a-f]{32}$"), kV2Re("[0-9a-fA-F]{64}");
std::string trim(std::string s) { auto ws = [](unsigned char c) { return std::isspace(c) != 0; };
    while (!s.empty() && ws(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
    while (!s.empty() && ws(static_cast<unsigned char>(s.back()))) s.pop_back(); return s; }
std::string lower(std::string s) { for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c))); return s; }
std::string bare(const std::string& p) { return p.rfind("\\\\?\\UNC\\", 0) == 0 ? "\\\\" + p.substr(8) : p.rfind("\\\\?\\", 0) == 0 ? p.substr(4) : p; }
std::string norm(std::string p) { p = bare(p); for (char& c : p) if (c == '\\') c = '/'; const bool unc = p.rfind("//", 0) == 0;
    std::vector<std::string> parts, out; std::string cur;
    for (char c : p) { if (c == '/') { if (!cur.empty()) { parts.push_back(cur); cur.clear(); } } else cur.push_back(c); }
    if (!cur.empty()) parts.push_back(cur);
    for (const auto& s : parts) { if (s == ".") continue;
        if (s == "..") { if (!out.empty() && out.back() != "..") out.pop_back(); else if (unc) out.push_back(".."); continue; }
        out.push_back(s); }
    std::string r = unc ? "//" : (!p.empty() && p.front() == '/' ? "/" : "");
    for (std::size_t i = 0; i < out.size(); ++i) { if (i) r += "/"; r += out[i]; }
    return r; }
std::string canon(const std::string& raw) { const std::string p = norm(raw); if (p.empty()) return {};
    std::error_code ec; auto x = fs::weakly_canonical(fs::path(p), ec); if (ec) return {};
    std::string k = norm(x.generic_string());
#ifdef _WIN32
    k = lower(k);
#endif
    return k; }
bool within_c(const std::string& k, const std::set<std::string>& rs) { if (k.empty()) return false;
    for (const auto& r : rs) if (!r.empty() && (k == r || k.rfind(r.back() == '/' ? r : r + "/", 0) == 0)) return true;
    return false; }
bool within(const std::string& t, const std::set<std::string>& roots) { const std::string k = canon(t);
    std::set<std::string> cs; for (const auto& r : roots) cs.insert(canon(r)); return within_c(k, cs); }
bool within_lex(const std::string& t, const std::set<std::string>& roots) { std::set<std::string> ls;
    for (const auto& r : roots) ls.insert(lower(norm(r)));
    return within_c(lower(norm(t)), ls); }
std::set<std::string> roots_of(const WebRouteDeps& d) { std::set<std::string> r;
    if (d.store) for (const auto& x : *d.store->snapshot()) { const std::string p = norm(x.save_path); if (!p.empty()) r.insert(p); }
    return r; }
Json arr(const std::vector<std::string>& v) { Json a = Json::array(); for (const auto& s : v) a.push_back(s); return a; }
bool obj_body(const std::string& raw, Json& b, contracts::HttpResponse& e) { b = parse_body(raw); if (!b.is_null()) return true;
    e = route_error_response(400, "请求体必须是合法 JSON 对象", "invalid_json"); return false; }
bool rel_gate(const WebRouteDeps& d, contracts::HttpResponse& e) { auto c = current_config(d); if (c && c->relocate.enabled) return true;
    e = route_error_response(403, kRelGate, "relocate_disabled"); return false; }
void cmd_err(WebCommandProcessResult& o, int s, const char* code, const std::string& d) {
    o.http_status = s; o.error_code = code; o.error = d;
    o.result = {{"detail", d}, {"http_status", s}, {"error_code", code}, {"code", code}}; }
Json read_json(const std::string& p) { std::ifstream f(p, std::ios::binary); if (!f) return nullptr;
    try { return Json::parse(f); } catch (const std::exception&) { return nullptr; } }
std::string env_path(const char* k, const std::string& fb) { const char* v = std::getenv(k); return v && *v ? std::string(v) : fb; }
std::string data_dir(const WebRouteDeps& d) { return d.config && d.config->runtime ? d.config->runtime->data_dir : "auto-qb-data"; }
std::string keys_path(const WebRouteDeps& d) { const std::string sf = d.config && d.config->runtime ? d.config->runtime->state_file : "auto-qb-data/state.json";
    const auto pos = sf.find_last_of("/\\"); return (pos == std::string::npos ? std::string(".") : sf.substr(0, pos)) + "/webui-keys.json"; }
bool valid_keys(const Json& d, Json& clean) {
    if (!d.is_object()) return false;
    auto sv = d.find("schema_version"), tp = d.find("template"), ov = d.find("overrides");
    if (sv == d.end() || !sv->is_number_integer() || sv->get<std::int64_t>() != 1 || tp == d.end() || !tp->is_string() ||
        tp->get<std::string>().empty() || ov == d.end() || !ov->is_object()) return false;
    Json out = Json::object();
    for (auto it = ov->begin(); it != ov->end(); ++it) { if (!it->is_string()) return false;
        const std::string v = it->get<std::string>(); if (!v.empty() && !std::regex_match(v, kKeyRe)) return false; out[it.key()] = v; }
    clean = {{"schema_version", 1}, {"template", tp->get<std::string>()}, {"overrides", std::move(out)}}; return true; }
Json load_keys(const WebRouteDeps& d) { const std::string p = keys_path(d);
    for (const std::string& c : {p, p + ".bak"}) { Json clean;
        try { if (valid_keys(Json::parse(std::ifstream(c)), clean)) return clean; } catch (const std::exception&) {} }
    return {{"schema_version", 1}, {"template", "aqb-default"}, {"overrides", Json::object()}}; }
WebCommandProcessResult write_keys(const Json& d, const WebRouteDeps& dep) { WebCommandProcessResult r; Json clean;
    if (!valid_keys(d, clean)) { cmd_err(r, 422, "invalid_keys_doc", kKeysShape); return r; }
    const std::string p = keys_path(dep), tmp = p + ".tmp";
    { std::ofstream o(tmp, std::ios::binary); o << clean.dump(2) << "\n"; if (!o) { cmd_err(r, 500, "keys_write_failed", "快捷键配置文件不可写"); return r; } }
    std::error_code ec;
    if (fs::exists(p, ec)) { ec.clear(); fs::rename(p, p + ".bak", ec);
        if (ec) { fs::remove(tmp, ec); cmd_err(r, 500, "keys_write_failed", "快捷键配置备份失败"); return r; } }
    ec.clear(); fs::rename(tmp, p, ec);
    if (ec) { fs::remove(tmp, ec); cmd_err(r, 500, "keys_write_failed", "快捷键配置文件替换失败"); return r; }
    r.result = std::move(clean); return r; }
Json chain_node(const std::string& p, const char* t, const char* s, const char* reason, const std::string& tgt = "", long long nl = 0) {
    return {{"path", norm(p)}, {"type", t}, {"status", s}, {"reason", reason}, {"target", tgt}, {"nlink", nl}, {"attribution", {{"auto", false}}}}; }
Json probe_chain(const std::string& start, const std::set<std::string>& roots) {
    Json nodes = Json::array(); const std::string sn = norm(start);
    auto result = [&] { return Json{{"start", sn}, {"env", "local"}, {"max_hops", 8},
        {"probed_at", std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count()}, {"nodes", nodes}}; };
    if (sn.empty()) { nodes.push_back(chain_node("", "unknown", "unknown", "种子记录没有可用路径")); return result(); }
    if (!within_lex(sn, roots)) { nodes.push_back(chain_node(sn, "unknown", "outside_scope", "起点在允许根之外, 未探测")); return result(); }
    std::set<std::string> seen; std::string cur = sn; int hops = 0; std::error_code ec;
    while (true) {
        const std::string key = lower(norm(cur));
        if (key.empty() || !seen.insert(key).second) { nodes.push_back(chain_node(cur, "unknown", "cycle", "检测到环: 该路径已出现过")); break; }
        const fs::file_status st = fs::symlink_status(fs::path(cur), ec);
        if (ec == std::errc::permission_denied) { nodes.push_back(chain_node(cur, "unknown", "permission_denied", "权限不足, 无法探测")); break; }
        if (ec || st.type() == fs::file_type::not_found) { nodes.push_back(chain_node(cur, "unknown", "missing", "路径不存在")); break; }
        if (st.type() != fs::file_type::symlink) { const char* t = st.type() == fs::file_type::directory ? "dir" : st.type() == fs::file_type::regular ? "file" : "unknown";
            nodes.push_back(chain_node(cur, t, "ok", "", "", static_cast<long long>(fs::hard_link_count(fs::path(cur), ec)))); break; }
        const long long nl = static_cast<long long>(fs::hard_link_count(fs::path(cur), ec));
        const fs::path tgt = fs::read_symlink(fs::path(cur), ec);
        if (ec) { nodes.push_back(chain_node(cur, "symlink", "unknown", "链接目标无法读取", "", nl)); break; }
        const std::string ts = norm(tgt.generic_string());
        const std::string next = tgt.is_absolute() ? ts : norm((fs::path(cur).parent_path() / tgt).generic_string());
        nodes.push_back(chain_node(cur, "symlink", "ok", "", next, nl));
        if (++hops > 8) { nodes.push_back(chain_node(next, "unknown", "limit", "超过 8 跳上限, 未继续展开")); break; }
        if (!within_lex(next, roots)) { nodes.push_back(chain_node(next, "unknown", "outside_scope", "目标在允许根之外, 未展开")); break; }
        cur = next; }
    return result(); }
std::vector<std::string> window_jobs(const WebRouteDeps& d, const std::string& want) {
    std::vector<std::string> v; std::error_code ec; const fs::path dir = fs::path(data_dir(d)) / "relocate";
    if (!fs::is_directory(dir, ec)) return v;
    for (const auto& e : fs::directory_iterator(dir, ec)) { const std::string n = e.path().filename().string();
        if (n.size() <= 10 || n.substr(n.size() - 10) != ".spec.json") continue;
        const std::string id = n.substr(0, n.size() - 10); if (!want.empty() && id != want) continue;
        const Json j = read_json((dir / (id + ".json")).string()); const std::string ph = j.is_object() ? j.value("phase", std::string()) : "";
        if (ph == "armed" || ph == "rewritten") v.push_back(id); }
    std::sort(v.begin(), v.end()); return v; }
Json finalize_face(const Json& j, const WebRouteDeps& d) {
    const std::string jid = j.value("job_id", std::string()), ph = j.value("phase", std::string()), reason = j.value("reason", std::string());
    const bool vf = reason == "verify_failed", cd = reason == "chain_deps", mg = reason == "members_gone";
    Json face = {{"job_id", jid}, {"phase", ph}, {"window", ph == "armed" || ph == "rewritten"},
        {"pending", 0}, {"daemon_stale", false}, {"verify_failed", vf}, {"chain_deps", cd}, {"members_gone", mg},
        {"note", vf || cd || mg ? j.value("last_error", std::string()) : ""}};
    const fs::path dir = fs::path(data_dir(d)) / "relocate";
    const Json spec = read_json((dir / (jid + ".spec.json")).string());
    if (!spec.is_object() || trim(spec.value("bt_backup", std::string())).empty()) return face;
    const Json jr = read_json((dir / (jid + ".json")).string());
    const std::string jph = jr.is_object() ? jr.value("phase", std::string()) : "";
    if (jph == "done" || jph == "cancelled" || jph == "failed" || jph == "superseded") return face;
    std::vector<std::string> ms;
    if (spec.contains("members") && spec.at("members").is_array()) for (const auto& m : spec.at("members"))
        if (m.is_object()) { const std::string k = m.value("hash_v1", m.value("hash_v2", std::string())); if (!k.empty()) ms.push_back(k); }
    else if (spec.contains("hashes") && spec.at("hashes").is_array()) for (const auto& h : spec.at("hashes"))
        if (h.is_string()) ms.push_back(h.get<std::string>());
    const Json rw = (jr.is_object() && jr.contains("rewrites") && jr.at("rewrites").is_object()) ? jr.at("rewrites") : Json::object();
    static const std::set<std::string> settled = {"rewritten", "already", "unmatched", "member_gone"};
    int pending = 0;
    for (const auto& k : ms) { auto it = rw.find(k);
        const std::string st = it != rw.end() && it->is_object() ? it->value("status", std::string()) : "";
        if (!settled.count(st)) ++pending; }
    face["pending"] = pending;
    auto cfg = current_config(d);
    const std::string host = cfg && cfg->qb ? cfg->qb->host : "127.0.0.1";
    const int port = cfg && cfg->qb ? cfg->qb->port : 8080;
    std::string key = host + "_" + std::to_string(port);
    for (char& c : key) if (!std::isalnum(static_cast<unsigned char>(c)) && c != '.' && c != '_' && c != '-') c = '_';
    const Json ds = read_json((dir / ("daemon." + key + ".json")).string());
    bool stale = true;
    if (ds.is_object()) { const double ts = ds.value("ts", 0.0); const int pid = ds.value("pid", 0);
        if (pid > 0 && ts > 0) {
#ifdef _WIN32
            HANDLE h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, static_cast<DWORD>(pid));
            bool alive = false; if (h) { DWORD code = 0; alive = GetExitCodeProcess(h, &code) && code == STILL_ACTIVE; CloseHandle(h); }
#else
            const bool alive = ::kill(pid, 0) == 0;
#endif
            const double now = std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
            stale = !alive || (now - ts) > 60.0; } }
    face["daemon_stale"] = stale;
    return face; }
std::vector<std::string> qb_suffixes(const std::string& dir, const std::string& ext) {
    std::vector<std::string> o{""}; std::error_code ec; if (!fs::is_directory(dir, ec)) return o;
    for (const auto& e : fs::directory_iterator(dir, ec)) { std::string n = e.path().filename().string();
        if (n.rfind("qBittorrent", 0) != 0) continue; n = n.substr(11);
        if (!ext.empty()) { if (n.size() <= ext.size() || n.substr(n.size() - ext.size()) != ext) continue; n.erase(n.size() - ext.size()); }
        if (!n.empty() && n.front() == '_') o.push_back(n); }
    std::sort(o.begin(), o.end()); o.erase(std::unique(o.begin(), o.end()), o.end()); return o; }
struct Qual { bool ok = false; std::string reason; std::set<std::string> ids; bool queue = false; };
Qual qualify(const std::string& path) {
    Qual q; std::error_code ec; if (!fs::is_directory(path, ec)) { q.reason = "目录不存在"; return q; }
    for (const auto& e : fs::directory_iterator(path, ec)) { if (!e.is_regular_file(ec)) continue;
        const std::string n = e.path().filename().string(); std::smatch m;
        if (n == "queue") q.queue = true; else if (std::regex_match(n, m, kFastRe)) q.ids.insert(lower(m[1].str())); }
    if (ec) { q.reason = "目录不可读"; return q; }
    if (q.ids.empty() && !q.queue) { q.reason = "无 .fastresume 与 queue 文件(空目录或非 BT_backup 形态)"; return q; }
    q.ok = true; q.reason = (q.ids.empty() ? "" : "fastresume x" + std::to_string(q.ids.size())) + (q.queue ? (q.ids.empty() ? "" : " + ") + std::string("queue") : "");
    return q; }
Json bt_probe(const WebRouteDeps& d) {
    std::vector<std::string> notes; bool online = false; std::set<std::string> ids;
    if (d.qb) try { for (const auto& t : d.qb->torrents_info()) { online = true;
        if (std::regex_match(t.hash_v1, kHashRe)) ids.insert(lower(t.hash_v1));
        if (std::regex_match(t.hash_v2, kV2Re)) ids.insert(lower(t.hash_v2.substr(0, 40)));
    } } catch (const std::exception& e) { notes.push_back("qB /torrents/info 不可达(" + contracts::ErrorEventRing::sanitize(e.what()) + "): 按离线降级, hash 自证未参与"); }
    const std::string home = env_path("HOME", env_path("USERPROFILE", "."));
    std::vector<std::pair<std::string, std::string>> cands;
#ifdef _WIN32
    notes.push_back("Windows 默认 profile(Qt AppLocalDataLocation, 无 data 中间层)");
    const std::string dr = env_path("LOCALAPPDATA", home + "/AppData/Local");
    for (const auto& s : qb_suffixes(env_path("APPDATA", home + "/AppData/Roaming"), "")) cands.emplace_back(dr + "/qBittorrent" + s + "/BT_backup", s);
#else
#ifdef __APPLE__
    notes.push_back("macOS 默认 profile(~/Library/Application Support)");
    for (const auto& s : qb_suffixes(home + "/Library/Preferences", ".ini")) cands.emplace_back(home + "/Library/Application Support/qBittorrent" + s + "/BT_backup", s);
#else
    notes.push_back("Linux 默认 profile(4.3.0+ 布局)"); const std::string dr = env_path("XDG_DATA_HOME", home + "/.local/share");
    for (const auto& s : qb_suffixes(env_path("XDG_CONFIG_HOME", home + "/.config"), "")) {
        cands.emplace_back(dr + "/qBittorrent" + s + "/BT_backup", s); cands.emplace_back(dr + "/data/qBittorrent" + s + "/BT_backup", s); }
#endif
#endif
    notes.push_back("探测覆盖面 = 默认 profile / --configuration 后缀(便携 exe 旁 profile/ 未探测): --profile 与 QBT_PROFILE 自定义 profile, 便携安装及远程 qB(跨机)不可静态探测, 未产生候选, 手动键兜底");
    Json st_raw = "";
    if (d.qb) try { const Json prefs = d.qb->app_preferences_json();
        if (prefs.is_object() && prefs.contains("resume_data_storage_type")) st_raw = prefs.at("resume_data_storage_type");
        else notes.push_back("qB 偏好缺少 resume_data_storage_type: SQLite 存储模式未排除");
    } catch (const std::exception&) { notes.push_back("qB 偏好不可读: resume_data_storage_type 未知, SQLite 存储模式未排除"); }
    const std::string st = st_raw.is_number() ? (st_raw.get<double>() == 1 ? "1" : st_raw.get<double>() == 0 ? "0" : st_raw.dump())
        : lower(trim(st_raw.is_string() ? st_raw.get<std::string>() : ""));
    auto cfg = current_config(d); const bool manual = cfg && !trim(cfg->relocate.bt_backup).empty();
    Json reports = Json::array(); std::set<std::string> seen; int qual = 0, hit = 0, matched_total = 0;
    for (const auto& [path, suf] : cands) { if (!seen.insert(path).second) continue;
        const Qual q = qualify(path); std::vector<std::string> hs;
        if (online) for (const auto& id : q.ids) if (ids.count(id)) hs.push_back(id);
        std::sort(hs.begin(), hs.end()); if (q.ok) ++qual; if (!hs.empty()) ++hit; matched_total += static_cast<int>(hs.size());
        reports.push_back({{"path", path}, {"origin", "default-profile"}, {"suffix", suf}, {"qualified", q.ok},
            {"qualification_reason", q.reason}, {"fastresume_count", static_cast<int>(q.ids.size())}, {"has_queue", q.queue},
            {"hash_matched", !hs.empty()}, {"matched_ids", arr(hs)}}); }
    std::string verdict, reason;
    if (st == "1" || st == "sqlite") { verdict = "unusable-sqlite";
        reason = "qB resume 数据存储为 SQLite: BT_backup 非主存储, fastresume 改写无效, 探测结果不可用(需在 qB 设置改回 Legacy 文件后端)"; }
    else { if (!st.empty() && st != "0" && st != "legacy")
            notes.push_back("qB resume_data_storage_type=" + st + " 非 Legacy 已知值: BT_backup 是否主存储存疑, 运行面预检将 fail-closed 拦截");
        if (manual) { verdict = "manual-set"; reason = "relocate.bt_backup 已手动配置(显式 > 推断): 探测仅供核对, 配置一字不改(D5)"; }
        else { if (!online) { notes.push_back("离线未自证: qB 离线或 hashes 不可得, hash 交集未参与裁决");
                notes.push_back("qB 离线: resume_data_storage_type 未知, SQLite 存储模式未排除(运行面预检仍会拦截)"); }
            if (!qual) { verdict = "miss"; reason = "零合格候选(共扫描 " + std::to_string(reports.size()) + " 个)"; }
            else if (qual == 1) { verdict = "hit"; reason = online && hit ? "唯一合格候选且 hash 自证通过(交集 " + std::to_string(matched_total) + " 个 TorrentID)"
                : online ? "唯一合格候选; qB 在线但 hash 交集为 0(候选可能属于其他实例), 未自证" : "唯一合格候选(qB 离线, 未自证)"; }
            else if (hit == 1) { verdict = "hit"; reason = std::to_string(qual) + " 个候选合格, hash 自证消歧命中唯一"; }
            else if (hit >= 2) { verdict = "ambiguous"; reason = std::to_string(qual) + " 个候选合格且其中 " + std::to_string(hit) + " 个 hash 命中, 无法消歧; 拒不猜测(D5), 手动键兜底"; }
            else { verdict = "ambiguous"; reason = std::to_string(qual) + " 个候选合格且 hash 自证不能消歧(全靠结构自证); 拒不猜测(D5), 手动键兜底"; } } }
    return {{"verdict", verdict}, {"reason", reason}, {"candidates", reports}, {"notes", arr(notes)},
            {"online", online}, {"manual_set", manual}, {"storage_type", st_raw}}; }
struct Tk { std::string k, s; Json v; };
struct Nd { std::string k, op, n; Json v; std::vector<Nd> a; };
struct Ex : std::runtime_error { using std::runtime_error::runtime_error; };
std::vector<Tk> lx(const std::string& s) {
    if (trim(s).empty()) throw Ex("表达式不能为空");
    static const std::map<std::string, double> u = {{"b", 1}, {"kib", 1024}, {"mib", 1048576.0}, {"gib", 1073741824.0},
        {"tib", 1099511627776.0}, {"pib", 1125899906842624.0}, {"b/s", 1}, {"kib/s", 1024}, {"mib/s", 1048576.0},
        {"gib/s", 1073741824.0}, {"s", 1}, {"m", 60}, {"h", 3600}, {"d", 86400}};
    std::vector<Tk> t;
    for (std::size_t i = 0; i < s.size();) { unsigned char c = static_cast<unsigned char>(s[i]);
        if (std::isspace(c)) { ++i; continue; }
        if (c == '\'' || c == '"') { const char q = s[i++]; std::string v; bool ok = false;
            while (i < s.size()) { if (s[i] == '\\' && i + 1 < s.size()) { v.push_back(s[i + 1]); i += 2; continue; }
                if (s[i] == q) { ++i; ok = true; break; } v.push_back(s[i++]); }
            if (!ok) throw Ex("字符串缺少结束引号"); t.push_back({"str", "", v}); continue; }
        if (std::isdigit(c)) { const auto col = s.find(':', i);
            if (col != std::string::npos && col - i <= 2 && col + 3 <= s.size() && std::isdigit(static_cast<unsigned char>(s[col + 1]))
                && std::isdigit(static_cast<unsigned char>(s[col + 2])) && (col + 3 == s.size() || (!std::isdigit(static_cast<unsigned char>(s[col + 3])) && s[col + 3] != ':'))) {
                const int hh = std::stoi(s.substr(i, col - i)), mm = std::stoi(s.substr(col + 1, 2));
                if (hh > 23 || mm > 59) throw Ex("非法时间字面量 '" + s.substr(i, col + 3 - i) + "': 时间越界(须 00:00-23:59)");
                t.push_back({"hhmm", s.substr(i, col + 3 - i), Json(hh * 60 + mm)}); i = col + 3; continue; }
            std::size_t j = i;
            while (j < s.size() && (std::isdigit(static_cast<unsigned char>(s[j])) || s[j] == '.')) ++j;
            const std::string num = s.substr(i, j - i); i = j; std::string un;
            while (i < s.size() && (std::isalnum(static_cast<unsigned char>(s[i])) || (s[i] == '/' && i + 1 < s.size() && (s[i + 1] == 's' || s[i + 1] == 'S')))) un.push_back(s[i++]);
            const std::string lo = lower(un); if (!lo.empty() && !u.count(lo)) throw Ex("非法字面量 '" + num + un + "'");
            t.push_back({"num", num + un, Json(std::stod(num) * (u.count(lo) ? u.at(lo) : 1.0))}); continue; }
        if (std::string("()[],").find(s[i]) != std::string::npos) { t.push_back({std::string(1, s[i]), std::string(1, s[i]), nullptr}); ++i; continue; }
        if (s.compare(i, 2, ">=") == 0 || s.compare(i, 2, "<=") == 0 || s.compare(i, 2, "==") == 0 || s.compare(i, 2, "!=") == 0) {
            t.push_back({"op", s.substr(i, 2), nullptr}); i += 2; continue; }
        if (std::string("><=+-*/%~").find(s[i]) != std::string::npos) { t.push_back({"op", std::string(1, s[i]), nullptr}); ++i; continue; }
        if (std::isalpha(c) || c == '_') { std::size_t j = i;
            while (j < s.size() && (std::isalnum(static_cast<unsigned char>(s[j])) || s[j] == '_' || s[j] == '.')) ++j;
            const std::string w = s.substr(i, j - i); i = j;
            if (w == "and" || w == "or" || w == "not" || w == "in") t.push_back({"op", w, nullptr});
            else if (w == "true" || w == "false") t.push_back({"bool", w, Json(w == "true")});
            else t.push_back({"name", w, Json(w)}); continue; }
        throw Ex("非法字符 '" + std::string(1, s[i]) + "'"); }
    t.push_back({"eof", "", nullptr}); return t; }
class P {
public:
    explicit P(std::vector<Tk> t) : t_(std::move(t)) {}
    Nd parse() { auto [n, used] = lvl(false); if (pk().k != "eof") throw Ex("表达式结尾有多余内容 '" + pk().s + "'"); return n; }
private:
    const Tk& pk() const { return t_[i_]; }
    Tk nx() { return t_[i_++]; }
    static void second(const std::string& u, const std::string& op) { if (!u.empty()) throw Ex("同一括号内只能有一个运算符(已有 '" + u + "', 又出现 '" + op + "') —— 请用括号分组"); }
    std::pair<Nd, std::string> lvl(bool nested) {
        if (nested && ++d_ > 64) throw Ex("表达式嵌套超过上限 64 层");
        std::string used; Nd n;
        if (pk().k == "op" && (pk().s == "not" || pk().s == "-" || pk().s == "+")) { const std::string op = nx().s; Nd a = prim();
            if (op != "not" && a.k == "lit" && a.v.is_number()) n = {"lit", "", "", op == "-" ? Json(-a.v.get<double>()) : a.v, {}};
            else { used = op; n = {"unary", op, "", nullptr, {a}}; } } else n = prim();
        if (pk().k == "op") { const std::string op = pk().s;
            static const std::set<std::string> bin = {">=", "<=", "==", "!=", "=", ">", "<", "and", "or", "in", "~", "+", "-", "*", "/", "%"};
            if (!bin.count(op)) throw Ex("运算符 '" + op + "' 不能出现在中缀位置");
            second(used, op); nx(); if (pk().k == "op") second(op, pk().s);
            n = {"binary", op == "=" ? "==" : op, "", nullptr, {n, prim()}}; }
        if (nested) --d_; return {n, used}; }
    Nd prim() { const Tk t = pk();
        if (t.k == "(") { nx(); Nd n = lvl(true).first; if (pk().k != ")") throw Ex("括号未闭合"); nx(); return n; }
        if (t.k == "[" || t.k == "name") { const bool list = t.k == "["; nx();
            if (!list && pk().k != "(") { if (t.s.find('.') == std::string::npos) throw Ex("标识符必须带作用域前缀(tor.* / tracker.* / sys.*): '" + t.s + "'");
                return {"name", "", t.s, nullptr, {}}; }
            if (!list) nx();
            const std::string close = list ? "]" : ")"; Nd n{list ? "list" : "call", "", list ? "" : t.s, nullptr, {}};
            if (pk().k != close) while (true) { n.a.push_back(lvl(true).first); if (pk().k != ",") break; nx(); }
            if (pk().k != close) throw Ex(list ? "列表字面量未闭合(缺少 ']')" : "函数 '" + t.s + "' 的参数括号未闭合");
            nx(); if (t.s.find('.') != std::string::npos) throw Ex("函数名不带作用域前缀: '" + t.s + "'"); return n; }
        if (t.k == "num" || t.k == "hhmm" || t.k == "str" || t.k == "bool") { nx(); return {"lit", "", "", t.v, {}}; }
        if (t.k == "op") throw Ex("缺少操作数: 运算符 '" + t.s + "' 位置不对");
        throw Ex("意外的 '" + (t.k == "eof" ? std::string("表达式结尾") : t.s) + "'"); }
    std::vector<Tk> t_; std::size_t i_ = 0, d_ = 0; };
enum class Ty { N, B, S, L, A };
std::string tlabel(Ty t) { return t == Ty::N ? "数值" : t == Ty::B ? "布尔" : t == Ty::S ? "字符串" : t == Ty::L ? "列表" : "任意"; }
Ty vtype(const Json& v) { return v.is_boolean() ? Ty::B : v.is_number() ? Ty::N : v.is_string() ? Ty::S : v.is_array() ? Ty::L : Ty::A; }
Ty ntype(const std::string& k) {
    static const std::map<std::string, Ty> tab = [] { std::map<std::string, Ty> m;
        auto add = [&](Ty t, const char* s) { std::istringstream is(s); std::string n; while (is >> n) m[n] = t; };
        add(Ty::N, "tor.size tor.total_size tor.total_wasted tor.amount_left tor.downloaded tor.uploaded tor.download_speed tor.dl_limit tor.up_limit tor.added_on tor.completion_on tor.seeding_time tor.seeding_time_limit tor.eta tor.progress tor.progress_pct tor.ratio tor.ratio_limit tor.availability tor.priority tor.num_seeds tor.num_complete tor.connections_count tor.connections_limit tor.pieces_have tor.pieces_num tor.piece_size tor.trackers_count tor.tags_count tor.age tor.idle "
                  "sys.now sys.hour sys.minute sys.time_of_day sys.dow sys.dom sys.torrent_count sys.downloading_count sys.seeding_count sys.dl_speed sys.up_speed sys.dl_limit sys.up_limit");
        add(Ty::B, "tor.auto_tmm tor.seq_dl tor.super_seeding tor.force_start tor.private tor.has_metadata tor.has_tracker_error tor.has_tracker_warning tor.is_paused tor.is_downloading tor.is_uploading tor.is_checking tor.is_errored tor.hr_condition_met tor.hr_local_triggered tor.hr_satisfied sys.alt_speed_on");
        add(Ty::S, "tor.name tor.state tor.category tor.save_path tor.content_path tor.root_path tor.comment tor.created_by tor.tracker tor.tags_raw tracker.name tracker.url");
        add(Ty::L, "tor.tags tracker.groups tracker.names"); return m; }();
    auto it = tab.find(k); return it == tab.end() ? Ty::A : it->second; }
Ty cop(const std::string& op, Ty l, Ty r) {
    const bool ar = op.size() == 1 && std::string("+-*/%").find(op) != std::string::npos;
    if (l == Ty::A || r == Ty::A) return ar ? Ty::N : Ty::B;
    if (ar) { if (l != Ty::N || r != Ty::N) throw Ex("'" + op + "' 两侧都必须是数值, 得到 " + tlabel(l) + " 与 " + tlabel(r)); return Ty::N; }
    if (op == ">" || op == "<" || op == ">=" || op == "<=") { if (!((l == Ty::N && r == Ty::N) || (l == Ty::S && r == Ty::S))) throw Ex("'" + op + "' 两侧必须同为数值或同为字符串"); return Ty::B; }
    if ((op == "==" || op == "!=") && l != r && !(l == Ty::N && r == Ty::N)) throw Ex("'" + op + "' 两侧类型不一致: " + tlabel(l) + " 与 " + tlabel(r));
    if ((op == "and" || op == "or") && (l != Ty::B || r != Ty::B)) throw Ex("'" + op + "' 两侧都必须是布尔");
    if (op == "in" && r != Ty::L && r != Ty::S) throw Ex("'in' 右侧必须是列表或字符串");
    if (op == "~" && ((l != Ty::S && l != Ty::L) || r != Ty::S)) throw Ex("'~' 左侧必须是字符串或列表, 右侧为模式字符串");
    if (op != "and" && op != "or" && op != "in" && op != "~" && op != "==" && op != "!=" && op != ">" && op != "<" && op != ">=" && op != "<=") throw Ex("未知运算符 '" + op + "'");
    return Ty::B; }
Ty sty(const Nd& n, std::set<std::string>& used) {
    if (n.k == "lit") return vtype(n.v);
    if (n.k == "name") { if (ntype(n.n) == Ty::A) throw Ex("未知取值 '" + n.n + "'"); used.insert(n.n); return ntype(n.n); }
    if (n.k == "list") { for (const auto& a : n.a) sty(a, used); return Ty::L; }
    if (n.k == "call") {
        static const std::map<std::string, std::pair<int, Ty>> fn = {{"freespace", {1, Ty::N}}, {"disk_total", {1, Ty::N}}, {"disk_used", {1, Ty::N}},
            {"exists", {1, Ty::B}}, {"file_count", {0, Ty::N}}, {"raw", {1, Ty::A}}, {"len", {1, Ty::N}}, {"abs", {1, Ty::N}},
            {"round", {1, Ty::N}}, {"min", {2, Ty::N}}, {"max", {2, Ty::N}}, {"days", {1, Ty::N}}, {"hours", {1, Ty::N}}};
        auto it = fn.find(n.n); if (it == fn.end()) throw Ex("未知函数 '" + n.n + "'");
        if (static_cast<int>(n.a.size()) != it->second.first) throw Ex("函数 '" + n.n + "' 参数个数应为 " + std::to_string(it->second.first));
        for (const auto& a : n.a) sty(a, used); return it->second.second; }
    if (n.k == "unary") { const Ty t = sty(n.a[0], used);
        if (n.op == "not" && t != Ty::A && t != Ty::B) throw Ex("'not' 的操作数必须是布尔");
        if (n.op != "not" && t != Ty::A && t != Ty::N) throw Ex("'" + n.op + "' 的操作数必须是数值");
        return n.op == "not" ? Ty::B : Ty::N; }
    return cop(n.op, sty(n.a[0], used), sty(n.a[1], used)); }
double as_num(const Json& v, const std::string& w) { if (!v.is_number()) throw Ex(w + "必须是数值, 得到 " + tlabel(vtype(v))); return v.get<double>(); }
bool as_bool(const Json& v, const char* op) { if (!v.is_boolean()) throw Ex(std::string("'") + op + "' 的操作数必须是布尔"); return v.get<bool>(); }
Json nval(const std::string& k, const contracts::Torrent& r, const WebRouteDeps& d,
          std::map<std::string, Json>& cache) {
    const auto ic = cache.find("n|" + k); if (ic != cache.end()) return ic->second;
    Json v = [&]() -> Json {
    using Tr = contracts::Torrent; auto mk = [](auto p) { return [p](const Tr& t) { return Json(t.*p); }; };
#define M(f) {#f, mk(&Tr::f)},
    static const std::map<std::string, std::function<Json(const Tr&)>> tab = {
        M(size) M(total_size) M(total_wasted) M(amount_left) M(downloaded) M(uploaded) M(download_speed) M(dl_limit) M(up_limit)
        M(added_on) M(completion_on) M(seeding_time) M(seeding_time_limit) M(eta) M(priority) M(num_seeds) M(num_complete)
        M(connections_count) M(connections_limit) M(pieces_have) M(pieces_num) M(piece_size) M(trackers_count) M(progress)
        M(ratio) M(ratio_limit) M(availability) M(auto_tmm) M(seq_dl) M(super_seeding) M(force_start) M(is_private)
        M(has_metadata) M(has_tracker_error) M(has_tracker_warning) M(name) M(state) M(category) M(save_path)
        M(content_path) M(root_path) M(comment) M(created_by) M(tracker) };
#undef M
    if (k.rfind("tor.", 0) == 0) { const std::string f = k.substr(4); auto it = tab.find(f); if (it != tab.end()) return it->second(r);
        if (f == "private") return Json(r.is_private); if (f == "progress_pct") return Json(r.progress * 100.0);
        if (f == "tags_raw") return Json(r.tags);
        if (f == "tags") { Json a = Json::array(); for (const auto& t : r.tags) if (!t.empty()) a.push_back(t); return a; }
        if (f == "tags_count") { int n = 0; for (const auto& t : r.tags) if (!t.empty()) ++n; return Json(n); }
        const std::string st = lower(r.state);
        if (f == "is_paused") return Json(st.find("pause") != std::string::npos);
        if (f == "is_downloading") return Json(st.find("down") != std::string::npos);
        if (f == "is_uploading") return Json(st.find("up") != std::string::npos);
        if (f == "is_checking") return Json(st.find("check") != std::string::npos);
        if (f == "is_errored") return Json(st.find("error") != std::string::npos);
        if (f == "age") return Json(static_cast<double>(std::time(nullptr)) - r.added_on);
        if (f == "idle") throw Ex("tor.idle 需要 last_activity 字段, 当前 C++ 数据模型未支持, 拒绝复用 tor.age 给出错误结果");
        if (f == "hr_condition_met" || f == "hr_local_triggered" || f == "hr_satisfied") return Json(false); }
    if (k == "tracker.name") return Json("Unknown"); if (k == "tracker.url") return Json(r.tracker);
    if (k == "tracker.groups" || k == "tracker.names") return Json::array();
    if (k.rfind("sys.", 0) == 0) { const std::time_t now = std::time(nullptr); struct tm tm{};
#ifdef _WIN32
        localtime_s(&tm, &now);
#else
        localtime_r(&now, &tm);
#endif
        const std::string f = k.substr(4);
        if (f == "now") return Json(static_cast<double>(now)); if (f == "hour") return Json(tm.tm_hour);
        if (f == "minute") return Json(tm.tm_min); if (f == "time_of_day") return Json(tm.tm_hour * 60 + tm.tm_min);
        if (f == "dow") return Json(tm.tm_wday == 0 ? 7 : tm.tm_wday); if (f == "dom") return Json(tm.tm_mday);
        if (f == "torrent_count") return Json(static_cast<int>(d.store ? d.store->snapshot()->size() : 0));
        if (f == "downloading_count" || f == "seeding_count") { int n = 0;
            if (d.store) for (const auto& t : *d.store->snapshot()) { const std::string s = lower(t.state);
                if (f == "downloading_count" ? s.find("down") != std::string::npos : s.find("up") != std::string::npos) ++n; }
            return Json(n); }
        static const std::map<std::string, std::string> sk = {{"dl_speed", "dl_info_speed"}, {"up_speed", "up_info_speed"},
            {"dl_limit", "dl_rate_limit"}, {"up_limit", "up_rate_limit"}, {"alt_speed_on", "use_alt_speed_limits"}};
        const Json ss = d.qb ? d.qb->server_state() : nullptr; auto it = sk.find(f);
        if (!ss.is_object() || it == sk.end() || !ss.contains(it->second)) throw Ex("数据源不可用: qB 全局状态(server_state)尚未同步");
        return ss.at(it->second); }
        throw Ex("未知取值 '" + k + "'"); }();
    cache["n|" + k] = v; return v; }
Json ev(const Nd& n, const contracts::Torrent& r, const WebRouteDeps& dep, Json& tr,
        std::map<std::string, Json>& cache) {
    if (n.k == "lit") return n.v;
    if (n.k == "name") { Json v = nval(n.n, r, dep, cache); tr.push_back({{"kind", "name"}, {"name", n.n}, {"value", v}}); return v; }
    if (n.k == "list") { Json a = Json::array(); for (const auto& x : n.a) a.push_back(ev(x, r, dep, tr, cache)); return a; }
    if (n.k == "call") { std::vector<Json> vs; for (const auto& x : n.a) vs.push_back(ev(x, r, dep, tr, cache));
        const std::string ck = "c|" + n.n + "|" + Json(vs).dump();
        const auto ci = cache.find(ck); if (ci != cache.end()) { tr.push_back({{"kind", "call"}, {"name", n.n}, {"value", ci->second}}); return ci->second; }
        Json v = nullptr; const std::string& fn = n.n;
        if (fn == "len") { if (!vs[0].is_array() && !vs[0].is_string()) throw Ex("'len' 的参数不可计长"); v = static_cast<int>(vs[0].size()); }
        else if (fn == "abs") v = std::abs(as_num(vs[0], "该函数的参数"));
        else if (fn == "round") v = std::round(as_num(vs[0], "该函数的参数"));
        else if (fn == "min" || fn == "max") { const double a = as_num(vs[0], "该函数的参数"), b = as_num(vs[1], "该函数的参数"); v = fn == "min" ? std::min(a, b) : std::max(a, b); }
        else if (fn == "days") v = as_num(vs[0], "该函数的参数") * 86400;
        else if (fn == "hours") v = as_num(vs[0], "该函数的参数") * 3600;
        else if (fn == "exists" || fn == "freespace" || fn == "disk_total" || fn == "disk_used") {
            if (!vs[0].is_string()) throw Ex("'" + fn + "' 的参数必须是字符串");
            const std::string pp = vs[0].get<std::string>();
            if (!within(pp, roots_of(dep))) throw Ex("'" + fn + "' 路径不在允许的保存路径范围内: " + pp);
            std::error_code ec;
            if (fn == "exists") v = fs::exists(fs::path(pp), ec);
            else { const auto sp = fs::space(fs::path(pp), ec); if (ec) throw Ex("'" + fn + "' 路径不可访问: " + pp);
                v = fn == "freespace" ? static_cast<long long>(sp.available) : fn == "disk_total" ? static_cast<long long>(sp.capacity) : static_cast<long long>(sp.capacity - sp.free); } }
        else if (fn == "file_count") {
            if (!dep.qb) throw Ex("数据源不可用: qB 未连接(无法获取种子文件列表)");
            const std::string id = !r.hash_v1.empty() ? r.hash_v1 : (!r.hash_v2.empty() ? r.hash_v2 : r.id);
            try { const Json fs = dep.qb->torrents_files_json(id);
                if (!fs.is_array()) throw Ex("种子文件列表不是数组"); v = static_cast<int>(fs.size()); }
            catch (const std::exception& e) { throw Ex("file_count 数据源不可用: " + contracts::ErrorEventRing::sanitize(e.what())); } }
        else if (fn == "raw") v = nullptr; else throw Ex("未知函数 '" + fn + "'");
        cache[ck] = v; tr.push_back({{"kind", "call"}, {"name", fn}, {"value", v}}); return v; }
    if (n.k == "unary") { const Json v = ev(n.a[0], r, dep, tr, cache);
        return n.op == "not" ? Json(!as_bool(v, "not")) : Json(n.op == "-" ? -as_num(v, "'-' 的操作数") : as_num(v, "'+' 的操作数")); }
    const std::string& op = n.op;
    if (op == "and" || op == "or") { const bool l = as_bool(ev(n.a[0], r, dep, tr, cache), op.c_str());
        if (op == "and" && !l) return false; if (op == "or" && l) return true; return as_bool(ev(n.a[1], r, dep, tr, cache), op.c_str()); }
    const Json l = ev(n.a[0], r, dep, tr, cache), rv = ev(n.a[1], r, dep, tr, cache);
    const bool ar = op.size() == 1 && std::string("+-*/%").find(op) != std::string::npos;
    if (ar) { const double a = as_num(l, "'" + op + "' 的操作数"), b = as_num(rv, "'" + op + "' 的操作数");
        if ((op == "/" || op == "%") && b == 0) throw Ex("'" + op + "' 的除数为 0");
        return Json(op == "+" ? a + b : op == "-" ? a - b : op == "*" ? a * b : op == "/" ? a / b : std::fmod(a, b)); }
    if (op == ">" || op == "<" || op == ">=" || op == "<=") {
        if (!((l.is_number() && rv.is_number()) || (l.is_string() && rv.is_string()))) throw Ex("'" + op + "' 两侧必须同为数值或同为字符串");
        if (l.is_number()) { const double a = l.get<double>(), b = rv.get<double>(); return Json(op == ">" ? a > b : op == "<" ? a < b : op == ">=" ? a >= b : a <= b); }
        const std::string a = l.get<std::string>(), b = rv.get<std::string>(); return Json(op == ">" ? a > b : op == "<" ? a < b : op == ">=" ? a >= b : a <= b); }
    if (op == "==" || op == "!=") { if (vtype(l) != vtype(rv)) throw Ex("'" + op + "' 两侧类型不一致: " + tlabel(vtype(l)) + " 与 " + tlabel(vtype(rv)));
        if (l.is_array() && rv.is_array()) { std::set<Json> a(l.begin(), l.end()), b(rv.begin(), rv.end());
            return Json(op == "==" ? a == b : a != b); }
        return Json(op == "==" ? l == rv : l != rv); }
    if (op == "in") { if (rv.is_array()) { for (const auto& x : rv) if (x == l) return true; return false; }
        if (rv.is_string() && l.is_string()) return rv.get<std::string>().find(l.get<std::string>()) != std::string::npos;
        throw Ex("'in' 右侧不是可容纳取值的容器"); }
    if (op == "~") { if (!rv.is_string()) throw Ex("'~' 右侧模式必须是字符串");
        const std::string raw = rv.get<std::string>();
        const bool ic = raw.size() >= 12 && raw.substr(raw.size() - 12) == ":ignore_case";
        const std::string body = ic ? raw.substr(0, raw.size() - 12) : raw;
        const bool is_re = body.rfind("regex:", 0) == 0;
        const std::string core = is_re ? body.substr(6) : body;
        if (core.size() > 128) throw Ex("'regex:' 模式过长(上限 128 字符)");
        std::unique_ptr<std::regex> re;
        if (is_re) { int dp = 0; bool quant = false;
            for (std::size_t k = 0; k < core.size(); ++k) { const char c = core[k];
                if (c == '\\') { ++k; quant = false; continue; }
                if (c == '(') { ++dp; quant = false; continue; }
                if (c == ')') { --dp; quant = true; continue; }
                if (c == '+' || c == '*' || c == '?') { if (quant || dp > 0) throw Ex("'regex:' 禁止嵌套或重复量词(防 ReDoS)"); quant = true; continue; }
                if (c == '{') { const auto cl = core.find('}', k);
                    if (cl == std::string::npos || cl - k > 12 || quant || dp > 0) throw Ex("'regex:' 禁止嵌套量词或非法区间(防 ReDoS)");
                    for (char d : core.substr(k + 1, cl - k - 1)) if (!std::isdigit(static_cast<unsigned char>(d)) && d != ',') throw Ex("'regex:' 非法量词区间");
                    k = cl; quant = true; continue; }
                quant = false; }
            try { re = std::make_unique<std::regex>(core, ic ? std::regex::ECMAScript | std::regex::icase : std::regex::ECMAScript); }
            catch (const std::regex_error&) { return false; } }
        std::vector<std::string> tg;
        if (l.is_array()) { for (const auto& x : l) if (x.is_string()) tg.push_back(x.get<std::string>()); }
        else if (l.is_string()) tg.push_back(l.get<std::string>());
        else tg.push_back(l.dump());
        for (const std::string& t : tg) { if (t.size() > 4096) throw Ex("'~' 匹配目标过长(上限 4096 字符)");
            if (is_re) { if (std::regex_search(t, *re)) return true; }
            else if ((ic ? lower(t) : t) == (ic ? lower(core) : core)) return true; }
        return false; }
    throw Ex("未知运算符 '" + op + "'"); }
Json jsonable(const Json& v) { if (v.is_array()) { Json a = Json::array(); for (const auto& x : v) a.push_back(jsonable(x)); return a; }
    if (v.is_number() && !std::isfinite(v.get<double>())) return v.dump(); return v; }
void trace_walk(const Nd& n, const contracts::Torrent& r, const WebRouteDeps& d, Json& tr,
                std::map<std::string, Json>& cache) {
    Json sink = Json::array();
    if (n.k == "name") tr.push_back({{"kind", "name"}, {"name", n.n}, {"value", jsonable(nval(n.n, r, d, cache))}});
    else if (n.k == "call") { tr.push_back({{"kind", "call"}, {"name", n.n}, {"value", jsonable(ev(n, r, d, sink, cache))}}); for (const auto& a : n.a) trace_walk(a, r, d, tr, cache); }
    else if (n.k == "unary") trace_walk(n.a[0], r, d, tr, cache);
    else if (n.k == "binary") { trace_walk(n.a[0], r, d, tr, cache); trace_walk(n.a[1], r, d, tr, cache); }
    else if (n.k == "list") for (const auto& a : n.a) trace_walk(a, r, d, tr, cache); }
contracts::TorrentRef by_hash(const WebRouteDeps& d, const std::string& h) {
    if (!d.store || h.empty()) return nullptr; const auto snap = d.store->snapshot();
    if (const auto r = snap->find(h)) return r;
    const std::string lh = lower(h);
    for (const auto& t : snap->rows()) if (lower(t->hash_v1) == lh || lower(t->hash_v2) == lh) return t;
    return nullptr; }
std::string short_key_of(const contracts::Torrent& t) { using auto_qb::grouping::GroupingModule;
    const std::string dir = GroupingModule::path_normalize(t.save_path);
    const std::string prefix = dir.empty() || dir.back() == '/' ? dir : dir + "/"; std::set<std::string> rels;
    for (const std::string& p : {t.content_path, t.root_path}) { const std::string np = GroupingModule::path_normalize(p);
        if (np.size() > prefix.size() && np.compare(0, prefix.size(), prefix) == 0) rels.insert(np.substr(prefix.size())); }
    if (!t.name.empty()) rels.insert(GroupingModule::path_normalize(t.name));
    return GroupingModule::group_short_key({dir, {rels.begin(), rels.end()}}); }
// 模块事实源: 记录已登记到模块索引时短键取模块 GroupKey; 缺位回落快照近似键。
std::string short_key_of(const WebRouteDeps& d, const contracts::Torrent& t) {
    using auto_qb::grouping::GroupingModule;
    if (d.grouping) {
        if (const auto k = d.grouping->key_of_member(t.id)) return GroupingModule::group_short_key(*k);
    }
    return short_key_of(t);
}
contracts::HttpResponse handle_chain(const contracts::HttpRequest& q, const WebRouteDeps& d) {
    contracts::HttpResponse e; if (!rel_gate(d, e)) return e;
    const std::string h = trim(q.query.count("hash") ? q.query.at("hash") : "");
    if (!std::regex_match(h, kHashRe)) return route_error_response(422, "hash 参数非法(只接受 40/64 位十六进制种子 hash)", "invalid_hash");
    if (!d.store) return route_error_response(503, "qB 未连接", "qb_unavailable");
    const auto rec = by_hash(d, h); if (!rec) return route_error_response(404, "种子不存在", "torrent_not_found");
    const auto roots = roots_of(d); std::vector<std::string> cands;
    for (const auto& p : {rec->root_path, rec->content_path, rec->save_path}) if (!norm(p).empty()) cands.push_back(norm(p));
    if (cands.empty()) return route_error_response(404, "种子记录没有可用路径", "torrent_path_missing");
    std::string start = cands.front(); std::error_code ec;
    for (const auto& c : cands) if (within_lex(c, roots) && fs::exists(fs::path(c), ec)) { start = c; break; }
    const bool refresh = q.query.count("refresh") && trim(q.query.at("refresh")) == "1";
    const std::string key = "misc_chain|" + h + "|" + start; Json b; bool cached = false;
    if (!refresh && d.cache && d.cache->get(key, 20.0, b)) cached = true;
    else { b = probe_chain(start, roots); b["hash"] = h; if (d.cache) d.cache->put(key, b); }
    b["cached"] = cached; const auto jobs = window_jobs(d, "");
    if (!jobs.empty()) { const Json j = read_json((fs::path(data_dir(d)) / "relocate" / (jobs.front() + ".json")).string());
        b["finalize"] = finalize_face(j.is_object() ? j : Json{{"job_id", jobs.front()}, {"phase", "armed"}}, d); }
    return route_json_response(200, b); }
contracts::HttpResponse handle_dirs(const contracts::HttpRequest& q, const WebRouteDeps& d) {
    const auto rs = roots_of(d); Json roots = Json::array(); for (const auto& r : rs) roots.push_back(r);
    const std::string p = trim(q.query.count("path") ? q.query.at("path") : "");
    if (rs.empty() || p.empty()) { Json dirs = Json::array(); for (const auto& r : rs) dirs.push_back({{"name", r}, {"path", r}});
        return route_json_response(200, {{"path", ""}, {"parent", ""}, {"roots", roots}, {"dirs", dirs}}); }
    if (!within(p, rs)) return route_error_response(403, "路径不在允许的保存路径范围内", "path_outside_roots");
    const std::string t = norm(p); std::error_code ec;
    if (!fs::is_directory(fs::path(t), ec)) return route_error_response(404, "目录不存在或不可访问", "dir_not_found");
    std::vector<Json> items;
    for (const auto& x : fs::directory_iterator(fs::path(t), ec)) if (x.is_directory(ec) && within(x.path().generic_string(), rs))
        items.push_back({{"name", x.path().filename().string()}, {"path", norm(x.path().generic_string())}});
    if (ec) return route_error_response(404, "目录不可读", "dir_not_found");
    std::sort(items.begin(), items.end(), [](const Json& a, const Json& b) { return lower(a.value("name", std::string())) < lower(b.value("name", std::string())); });
    Json dirs = Json::array(); for (const auto& x : items) dirs.push_back(x);
    const std::string par = norm(fs::path(t).parent_path().generic_string());
    return route_json_response(200, {{"path", t}, {"parent", within(par, rs) ? par : ""}, {"roots", roots}, {"dirs", dirs}}); }
contracts::HttpResponse handle_open(const contracts::HttpRequest& q, const WebRouteDeps& d) {
    Json b; contracts::HttpResponse e; if (!obj_body(q.body, b, e)) return e;
    std::string kind, key, hash;
    if (!b.contains("kind") || !b.at("kind").is_string() || !string_field(b, "key", key) || !string_field(b, "hash", hash))
        return route_error_response(400, "kind/key/hash 必须是字符串", "invalid_payload");
    kind = trim(b.at("kind").get<std::string>());
    if (kind != "group" && kind != "torrent") return route_error_response(400, "kind 必须是 group 或 torrent", "invalid_kind");
    if (kind == "torrent" && trim(hash).empty()) return route_error_response(400, "hash 必须是非空字符串", "invalid_payload");
    if (!d.store) return route_error_response(503, "qB 未连接", "qb_unavailable");
    const auto snap = d.store->snapshot(); contracts::TorrentRef rep; bool same = true;
    if (kind == "torrent") { rep = by_hash(d, trim(hash)); if (!rep) return route_error_response(404, "辅种不存在", "torrent_not_found"); }
    else { key = trim(key); if (!std::regex_match(key, kShortRe)) return route_error_response(400, "分组标识无效", "invalid_group_key");
        std::vector<contracts::TorrentRef> mem;
        for (const auto& r : snap->rows()) if (short_key_of(d, *r) == key) { if (!rep) rep = r; mem.push_back(r); }
        if (!rep) return route_error_response(404, "分组已变更, 请刷新页面", "group_not_found");
        same = mem.size() <= 1;
        for (const char* attr : {"content_path", "root_path"}) { std::set<std::string> vs;
            for (const auto& m : mem) { const std::string v = norm(std::string(attr) == "content_path" ? m->content_path : m->root_path); if (!v.empty()) vs.insert(v); }
            if (vs.size() == 1) { same = true; break; } } }
    std::string target; bool sel = false;
    if (same && rep) {
        for (const std::string& c : {norm(rep->content_path), norm(rep->root_path)}) if (!c.empty() && fs::is_regular_file(fs::path(c))) { target = c; sel = true; break; }
        if (!sel) for (const std::string& c : {norm(rep->root_path), norm(rep->content_path)}) if (!c.empty() && fs::is_directory(fs::path(c))) { target = c; break; }
        if (target.empty()) target = norm(rep->save_path); } else if (rep) target = norm(rep->save_path);
    target = norm(target); std::error_code ec; const auto rs = roots_of(d);
    if (!within_lex(target, rs) || (fs::exists(fs::path(target), ec) && !within(target, rs)))
        return route_error_response(403, "路径不在允许的保存路径范围内", "path_outside_roots");
    if (sel ? !fs::is_regular_file(fs::path(target), ec) : (target.empty() || !fs::is_directory(fs::path(target), ec)))
        return route_error_response(404, sel ? "目标文件不存在或不可访问" : "目标目录不存在或不可访问", "open_target_not_found");
    // 能力判定在路径解析/白名单之后(对齐 Python fs.py): 容器/无头恒 false 即时 501,
    // 不投递命令; 能力 true 只入队(快照派生路径)。LocalOpenPathPort 起独立 worker
    // 线程异步执行 spawn/COM(对齐 Python open_path_isolated daemon), 回执走结果队列 drain。
    if (!d.open_path || !d.open_path->can_open_path())
        return route_error_response(501, kOpen501, "open_path_unsupported");
    const auto receipt = d.open_path->enqueue_open(target, sel);
    const std::string id = receipt.value("cmd_id", "");
    if (!receipt.value("queued", true)) {
        return route_error_response(503, receipt.value("error", "打开器已停止"), "open_path_unavailable");
    }
    // 同步替身端口仍带 result, 立即投影进注册表; 真实异步端口不带 result,
    // 终态由主循环 drain_open_results 用同一 cmd_id complete。
    if (d.web && !id.empty() && receipt.contains("result")) {
        d.web->commands().complete(id, receipt.at("result"), receipt.value("error", ""));
    }
    return route_json_response(200, Json{{"queued", true}, {"cmd_id", id}}); }
std::string tracker_host(const std::string& u) {
    const auto p = u.find("://"); if (p == std::string::npos) return {};
    std::string h = trim(u.substr(p + 3)); const auto end = h.find_first_of("/?#"); if (end != std::string::npos) h = h.substr(0, end);
    const auto at = h.rfind('@'); if (at != std::string::npos) h = h.substr(at + 1);
    if (h.size() > 1 && h.front() == '[') { const auto c = h.find(']'); if (c == std::string::npos) return {}; h = h.substr(1, c - 1); }
    else { const auto col = h.find(':'); if (col != std::string::npos) h = h.substr(0, col); }
    return h.empty() ? std::string() : lower(h); }
std::string default_tag(const std::string& dom) {
    const auto dot = dom.rfind('.'); if (dot == std::string::npos || dot == 0) return {};
    const auto prev = dom.rfind('.', dot - 1); const std::string p = dom.substr(prev == std::string::npos ? 0 : prev + 1, dot - (prev == std::string::npos ? 0 : prev + 1));
    if (p.empty() || std::all_of(p.begin(), p.end(), [](unsigned char c) { return std::isdigit(c); })) return {};
    std::string r = p; r[0] = static_cast<char>(std::toupper(static_cast<unsigned char>(r[0])));
    for (std::size_t i = 0; i + 1 < r.size(); ++i) { const std::string two = lower(r.substr(i, 2));
        if (two == "hd" || two == "pt") { r[i] = static_cast<char>(std::toupper(static_cast<unsigned char>(r[i])));
            r[i + 1] = static_cast<char>(std::toupper(static_cast<unsigned char>(r[i + 1]))); ++i; } }
    return r; }
Json tracker_entry(const std::vector<std::string>& ds) {
    auto shortest = [](const std::string& a, const std::string& b) { return a.size() != b.size() ? a.size() < b.size() : a < b; };
    const std::string rep = ds.empty() ? "" : *std::min_element(ds.begin(), ds.end(), shortest);
    return {{"domains", arr(ds)}, {"tags", arr({default_tag(rep)})}, {"upload_speed_limit", "0KiB/s"}, {"download_speed_limit", "0KiB/s"},
            {"hr", {{"required_seeding_time", "3D"}, {"required_share_ratio", 0}, {"extra_seeding_time", "12H"}, {"condition", "80%"}}}}; }
std::string tracker_name(const std::string& d, std::set<std::string>& taken) {
    std::string n = d; for (char& c : n) if (!std::isalnum(static_cast<unsigned char>(c)) && c != '_') c = '_';
    const std::string base = n; for (int i = 1; taken.count(n); ++i) n = base + "_" + std::to_string(i);
    taken.insert(n); return n; }
contracts::HttpResponse handle_sites(const WebRouteDeps& d) {
    if (!d.qb) return route_error_response(503, "qB 未连接", "qb_unavailable");
    std::vector<contracts::Torrent> ts;
    try { ts = d.qb->torrents_info(); }
    catch (const std::exception& e) { return route_error_response(502, std::string("扫描 qB tracker 失败: ") + contracts::ErrorEventRing::sanitize(e.what()), "tracker_scan_failed"); }
    std::vector<std::set<std::string>> per; std::set<std::string> all; std::size_t fail = 0;
    for (const auto& t : ts) { std::set<std::string> hs;
        try { const Json info = d.qb->torrents_trackers_json(t.id);
            if (info.is_array()) for (const auto& it : info) if (it.is_object() && it.contains("url") && it.at("url").is_string()) {
                const std::string h = tracker_host(it.at("url").get<std::string>()); if (!h.empty()) hs.insert(h); }
        } catch (const std::exception&) { ++fail; }
        per.push_back(hs); all.insert(hs.begin(), hs.end()); }
    if (fail * 2 > per.size()) return route_error_response(502, "扫描 qB tracker 批量失败(" + std::to_string(fail) + "/" +
        std::to_string(per.size()) + " 颗种子查询报错), 结果不可信: 请检查 qB 状态后重试", "tracker_scan_batch_failed");
    std::set<std::string> configured, taken, taken_g; auto cfg = current_config(d);
    if (cfg) for (const auto& tr : cfg->trackers) { configured.insert(tr.domains.begin(), tr.domains.end()); taken.insert(tr.name); taken_g.insert(tr.name); }
    std::set<std::string> miss;
    for (const auto& x : all) { bool cov = false;
        for (const auto& c : configured) if (x.find(c) != std::string::npos || c.find(x) != std::string::npos) { cov = true; break; }
        if (!cov) miss.insert(x); }
    Json sites = Json::array();
    for (const auto& x : miss) sites.push_back({{"name", tracker_name(x, taken)}, {"domain", x}, {"entry", tracker_entry({x})}});
    std::map<std::string, std::string> par; for (const auto& x : miss) par[x] = x;
    auto find = [&](std::string x) { while (par[x] != x) x = par[x] = par[par[x]]; return x; };
    for (const auto& hs : per) { std::vector<std::string> present;
        for (const auto& h : hs) if (miss.count(h)) present.push_back(h); std::sort(present.begin(), present.end());
        for (std::size_t i = 1; i < present.size(); ++i) { const std::string a = find(present[0]), b = find(present[i]); if (a != b) par[std::max(a, b)] = std::min(a, b); } }
    std::map<std::string, std::vector<std::string>> grouped; for (const auto& x : miss) grouped[find(x)].push_back(x);
    Json groups = Json::array(); auto shortest = [](const std::string& a, const std::string& b) { return a.size() != b.size() ? a.size() < b.size() : a < b; };
    for (const auto& [root, ds] : grouped) { const std::string rep = *std::min_element(ds.begin(), ds.end(), shortest);
        groups.push_back({{"name", tracker_name(rep, taken_g)}, {"domains", arr(ds)}, {"entry", tracker_entry(ds)}}); }
    return route_json_response(200, {{"torrents", static_cast<int>(ts.size())}, {"domains", static_cast<int>(all.size())}, {"sites", sites}, {"groups", groups}}); }
bool valid_finalize(const Json& b, bool& confirm, std::string& jid) {
    confirm = false; jid.clear();
    if (!b.is_object() || !b.contains("confirm") || !b.at("confirm").is_boolean() ||
        !b.contains("job_id") || !b.at("job_id").is_string()) return false;
    confirm = b.at("confirm").get<bool>(); jid = trim(b.at("job_id").get<std::string>());
    return !jid.empty(); }
contracts::HttpResponse handle_expr(const contracts::HttpRequest& q, const WebRouteDeps& d) {
    Json b; contracts::HttpResponse e; if (!obj_body(q.body, b, e)) return e;
    try { const std::string text = b.value("text", std::string()), hash = trim(b.value("hash", std::string()));
        const Nd root = P(lx(text)).parse(); std::set<std::string> used;
        if (sty(root, used) != Ty::B) throw Ex("条件表达式的结果必须是布尔");
        const std::vector<std::string> names(used.begin(), used.end());
        if (hash.empty()) return route_json_response(200, {{"ok", true}, {"used", arr(names)}, {"value", nullptr}, {"trace", Json::array()}});
        const auto rec = by_hash(d, hash);
        if (!rec) return route_json_response(200, {{"ok", false}, {"error", "找不到种子: " + hash.substr(0, 8)}, {"used", arr(names)}});
        Json trace = Json::array(), sink = Json::array(); std::map<std::string, Json> cache;
        const Json v = ev(root, *rec, d, sink, cache); trace_walk(root, *rec, d, trace, cache);
        return route_json_response(200, {{"ok", true}, {"used", arr(names)}, {"value", as_bool(v, "顶层")}, {"trace", trace}});
    } catch (const std::exception& err) { return route_json_response(200, {{"ok", false}, {"error", contracts::ErrorEventRing::sanitize(err.what())}}); } }
}  // namespace

const std::set<std::string>& misc_command_names() {
    static const std::set<std::string> names = {"fs_mkdir", "put_keys", "open_path", "relocate_finalize_now"}; return names; }
WebCommandProcessResult execute_misc_command(const contracts::WebCommand& c, const WebRouteDeps& d) {
    WebCommandProcessResult o; const auto& type = c.type; const auto& p = c.payload;
    if (!misc_command_names().count(type)) { cmd_err(o, 400, "unsupported_command", "暂不支持的 Web 命令类型: " + type); return o; }
    if (!p.is_object()) { cmd_err(o, 400, "invalid_payload", "payload 必须是 JSON 对象"); return o; }
    if (type == "relocate_finalize_now") {
        auto cfg = current_config(d); if (!cfg || !cfg->relocate.enabled) { cmd_err(o, 403, "relocate_disabled", kRelGate); return o; }
        bool confirm = false; std::string jid;
        if (!valid_finalize(p, confirm, jid)) { cmd_err(o, 400, "invalid_payload", "confirm 必须是布尔值且 job_id 必须是非空字符串"); return o; }
        if (!confirm) { o.result = {{"cls", "confirm"}, {"note", kFinalNote}}; return o; }
        if (window_jobs(d, trim(jid)).empty()) { o.result = {{"cls", "blocked"}, {"note", "当前没有处于收尾窗口的迁移任务, 无需关闭 qB"}}; return o; }
        if (!d.qb) { cmd_err(o, 503, "qb_unavailable", "qB 未连接"); return o; }
        try { d.qb->app_shutdown(); }
        catch (const std::exception& e) { o.result = {{"cls", "degraded"}, {"note", "关闭指令未送达(" + contracts::ErrorEventRing::sanitize(e.what()) + "), 请手动重启 qB 完成收尾"}}; return o; }
        catch (...) { o.result = {{"cls", "degraded"}, {"note", "关闭指令未送达(unknown), 请手动重启 qB 完成收尾"}}; return o; }
        o.result = {{"cls", "ok"}, {"note", "已向 qB 下达关闭指令, 待收尾改写完成后请手动重启 qB"}}; return o; }
    if (type == "put_keys") return write_keys(p, d);
    if (type == "open_path") {
        // 路径在路由层由快照派生 + 白名单/存在性校验; 命令层只做能力兜底与参数形态校验。
        if (!d.open_path || !d.open_path->can_open_path()) { cmd_err(o, 501, "open_path_unsupported", kOpen501); return o; }
        if (!p.contains("path") || !p.at("path").is_string()) {
            cmd_err(o, 400, "invalid_payload", "path 必须是字符串"); return o; }
        const std::string target = trim(p.at("path").get<std::string>());
        const bool select = p.contains("select") && p.at("select").is_boolean() && p.at("select").get<bool>();
        const auto receipt = d.open_path->enqueue_open(target, select);
        const std::string id = receipt.value("cmd_id", "");
        if (!receipt.contains("result")) {
            // 隔离 worker 异步执行: 请求线程只入队, 终态由主循环 drain 投递到 cmd_id。
            if (!receipt.value("queued", false)) {
                cmd_err(o, 503, "open_path_unavailable", receipt.value("error", "打开器已停止"));
                return o;
            }
            o.result = {{"queued", true}, {"cmd_id", id}};
            return o;
        }
        const Json result = receipt.at("result");
        // 同步替身端口: 失败如实回错误, 不伪造 ok(对齐 Python 失败回执 ok:false)。
        if (!result.value("ok", false)) {
            const std::string error = receipt.value("error", result.value("error", "打开目标文件夹失败"));
            cmd_err(o, 502, "open_path_failed", error);
            return o;
        }
        o.result = result;
        o.result["queued"] = true;
        o.result["cmd_id"] = id;
        return o;
    }
    if (!p.contains("name") || !p.at("name").is_string() || !p.contains("path") || !p.at("path").is_string()) {
        cmd_err(o, 400, "invalid_payload", "name/path 必须是字符串"); return o; }
    std::string name = trim(p.at("name").get<std::string>()), parent = norm(trim(p.at("path").get<std::string>()));
    if (name.empty() || name == "." || name == ".." || name.find('/') != std::string::npos || name.find('\\') != std::string::npos)
        { cmd_err(o, 400, "invalid_folder_name", "文件夹名不合法"); return o; }
    const auto roots = roots_of(d); const std::string cp = canon(parent);
    if (cp.empty() || !within(cp, roots)) { cmd_err(o, 403, "path_outside_roots", "路径不在允许的保存路径范围内"); return o; }
    std::error_code ec; const fs::path base(cp);
    if (!fs::is_directory(base, ec)) { cmd_err(o, 404, "dir_not_found", "目录不存在或不可访问"); return o; }
    const fs::path target = base / name; const std::string created = norm(target.generic_string());
    if (!within(created, roots)) { cmd_err(o, 403, "path_outside_roots", "路径不在允许的保存路径范围内"); return o; }
    if (fs::exists(target, ec)) { if (fs::is_directory(target, ec)) { o.result = {{"created", created}, {"existed", true}}; return o; }
        cmd_err(o, 409, "file_exists", "同名文件已存在"); return o; }
    if (!fs::create_directory(target, ec)) { const int v = ec.value();
        const bool ro = v == static_cast<int>(std::errc::permission_denied) || v == static_cast<int>(std::errc::operation_not_permitted) || v == static_cast<int>(std::errc::read_only_file_system);
        cmd_err(o, ro ? 403 : 400, ro ? "readonly_mount" : "mkdir_failed",
                ro ? "下载目录挂载为只读, 无法新建(容器部署默认 :ro; 确需新建请改 :rw 挂载)" : "新建失败: " + ec.message()); return o; }
    if (!within(created, roots)) { fs::remove(target, ec); cmd_err(o, 403, "path_outside_roots", "路径不在允许的保存路径范围内"); return o; }
    o.result = {{"created", created}, {"existed", false}}; return o; }
void register_misc_routes(WebRouteDispatcher& d) {
    d.add("GET", "/api/relocate/chain", handle_chain);
    d.add("POST", "/api/relocate/finalize-now", [](const auto& q, const auto& dep) {
        contracts::HttpResponse e; if (!rel_gate(dep, e)) return e; Json b; if (!obj_body(q.body, b, e)) return e;
        bool confirm = false; std::string jid;
        if (!valid_finalize(b, confirm, jid))
            return route_error_response(400, "confirm 必须是布尔值且 job_id 必须是非空字符串", "invalid_payload");
        if (!confirm) return route_json_response(200, {{"cls", "confirm"}, {"note", kFinalNote}});
        return dispatch_web_write(dep, "relocate_finalize_now", {{"confirm", true}, {"job_id", jid}}); });
    d.add("POST", "/api/relocate/bt_backup_probe", [](const auto&, const auto& dep) {
        try { return route_json_response(200, bt_probe(dep)); }
        catch (const std::exception& e) { return route_error_response(500, "BT_backup 探测内部异常(" + contracts::ErrorEventRing::sanitize(e.what()) + ")", "bt_backup_probe_failed"); } });
    d.add("GET", "/api/paths", [](const auto&, const auto& dep) { const auto rs = roots_of(dep);
        return route_json_response(200, {{"paths", arr({rs.begin(), rs.end()})}}); });
    d.add("GET", "/api/fs/dirs", handle_dirs);
    d.add("POST", "/api/fs/mkdir", [](const auto& q, const auto& dep) {
        Json b; contracts::HttpResponse e; if (!obj_body(q.body, b, e)) return e;
        if (!b.contains("name") || !b.at("name").is_string() || !b.contains("path") || !b.at("path").is_string())
            return route_error_response(400, "name 与 path 必须是字符串", "invalid_payload");
        std::string name = trim(b.at("name").get<std::string>()), parent = trim(b.at("path").get<std::string>());
        if (name.empty() || name == "." || name == ".." || name.find('/') != std::string::npos || name.find('\\') != std::string::npos)
            return route_error_response(400, "文件夹名不合法", "invalid_folder_name");
        const auto roots = roots_of(dep);
        if (parent.empty() || !within(parent, roots)) return route_error_response(403, "路径不在允许的保存路径范围内", "path_outside_roots");
        return dispatch_web_write(dep, "fs_mkdir", {{"path", norm(parent)}, {"name", name}}); });
    d.add("POST", "/api/open-path", handle_open);
    d.add("GET", "/api/keys", [](const auto&, const auto& dep) { return route_json_response(200, load_keys(dep)); });
    d.add("PUT", "/api/keys", [](const auto& q, const auto& dep) {
        Json b; contracts::HttpResponse e; if (!obj_body(q.body, b, e)) return route_error_response(422, "body 必须是对象", "invalid_keys_doc");
        Json clean; if (!valid_keys(b, clean)) return route_error_response(422, kKeysShape, "invalid_keys_doc");
        return dispatch_web_write(dep, "put_keys", clean); });
    d.add("GET", "/api/sites/missing", [](const auto&, const auto& dep) { return handle_sites(dep); });
    d.add("POST", "/api/expr/eval", handle_expr); }
}  // namespace auto_qb::app
