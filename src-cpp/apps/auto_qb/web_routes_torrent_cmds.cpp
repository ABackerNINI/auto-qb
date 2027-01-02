#include "web_routes.hpp"
#include <algorithm>
#include <cctype>
#include <cstdint>
#include <set>
#include <string>
#include <tuple>
#include <vector>
#include "auto_qb/contracts/error_event_ring.hpp"
#include "auto_qb/grouping/module.hpp"
#include "auto_qb/ops/module.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/relocate/module.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"

namespace auto_qb::app {
namespace {
using Json = contracts::WebJson;
constexpr const char* kSkipCheckGate = "跳检菜单未启用(配置键 web.skip_check_menu)";
constexpr std::size_t kMaxPrecheckHashes = 200;

void set_error(WebCommandProcessResult& out, int status,
               const std::string& code, const std::string& detail) {
    out.http_status = status; out.error_code = code; out.error = detail;
    out.result = {{"detail", detail}, {"http_status", status},
                  {"error_code", code}, {"code", code}};
}

bool begin_cmd(const contracts::HttpRequest& req, const WebRouteDeps& deps,
               std::string& hash, Json& body, contracts::HttpResponse& err) {
    if (!require_torrent_param(req, deps, hash, err)) return false;
    body = parse_body(req.body);
    if (!body.is_null()) return true;
    err = route_error_response(400, "请求体必须是合法 JSON 对象", "invalid_json");
    return false;
}

bool skip_check_enabled(const WebRouteDeps& deps, contracts::HttpResponse& err) {
    auto cfg = current_config(deps);
    if (cfg && cfg->web.skip_check_menu) return true;
    err = route_error_response(403, kSkipCheckGate, "skip_check_menu_disabled");
    return false;
}

bool skip_check_enabled_cmd(const WebRouteDeps& deps, WebCommandProcessResult& outcome) {
    auto cfg = current_config(deps);
    if (cfg && cfg->web.skip_check_menu) return true;
    set_error(outcome, 403, "skip_check_menu_disabled", kSkipCheckGate);
    return false;
}

std::vector<std::string> precheck_hashes(const Json& body) {
    std::vector<std::string> hashes;
    if (!body.contains("hashes") || !body.at("hashes").is_array()) return hashes;
    std::set<std::string> seen;
    for (const auto& item : body.at("hashes")) {
        std::string v;
        if (item.is_string()) v = item.get<std::string>();
        else if (item.is_number_integer()) v = std::to_string(item.get<std::int64_t>());
        else if (item.is_number_unsigned()) v = std::to_string(item.get<std::uint64_t>());
        if (!v.empty() && seen.insert(v).second) hashes.push_back(std::move(v));
        if (hashes.size() > kMaxPrecheckHashes) break;
    }
    return hashes;
}

// Same key formula as Python group_key_of: (path_normalize(save_path), sorted
// relative file paths).  Snapshot records carry name/content_path/root_path
// rather than the full qB file list; their normalized relative paths stand in
// for file_map keys so unrelated torrents sharing a directory are not merged.
std::string group_key_of_record(const contracts::Torrent& t) {
    using grouping::GroupingModule;
    const std::string dir = GroupingModule::path_normalize(t.save_path);
    const std::string prefix = dir.empty() || dir.back() == '/' ? dir : dir + "/";
    std::set<std::string> rels;
    for (const std::string& p : {t.content_path, t.root_path}) {
        const std::string np = GroupingModule::path_normalize(p);
        if (np.size() > prefix.size() && np.compare(0, prefix.size(), prefix) == 0)
            rels.insert(np.substr(prefix.size()));
    }
    if (!t.name.empty()) rels.insert(GroupingModule::path_normalize(t.name));
    std::string key = dir;
    // Length-prefixed encoding prevents '\x1f' inside a name/path from forging group-key boundaries.
    for (const auto& r : rels) { key += '\x1f'; key += std::to_string(r.size()); key += ':'; key += r; }
    return key;
}

// Partial-group delete_files write gate: membership comes from the module index when
// the hash is registered (grouping publishes an immutable index snapshot after every
// main-loop mutation, so this is safe to read on the HTTP worker thread); when the
// module is absent or the hash is not yet assigned (new-torrent pre-assign window) it
// falls back to the store snapshot approximate-key grouping, preserving prior behavior.
bool delete_files_allowed(const WebRouteDeps& deps, const std::string& hash,
                          std::string& code, std::string& detail) {
    if (!deps.grouping) {
        code = "write_gate_unavailable"; detail = "部分组文件删除闸门未接线"; return false;
    }
    const auto snap = deps.store->snapshot();
    const auto members = snapshot_group_members(*snap, hash, deps.grouping);
    if (members.size() > 1) {
        code = "partial_group";
        detail = "删除文件会破坏同组其它成员共享的文件(不可逆), 请改选整组后重试";
        return false;
    }
    return true;
}

contracts::HttpResponse handle_delete(const contracts::HttpRequest& req, const WebRouteDeps& deps) {
    std::string hash; Json body; contracts::HttpResponse err;
    if (!begin_cmd(req, deps, hash, body, err)) return err;
    bool delete_files = false;
    if (!bool_field(body, "delete_files", delete_files))
        return route_error_response(400, "delete_files 必须是布尔值", "invalid_payload");
    return dispatch_web_write(deps, "delete_torrent", {{"hash", hash}, {"delete_files", delete_files}});
}

contracts::HttpResponse handle_skip_check(const contracts::HttpRequest& req, const WebRouteDeps& deps) {
    contracts::HttpResponse err;
    if (!skip_check_enabled(deps, err)) return err;
    std::string hash; Json body;
    if (!begin_cmd(req, deps, hash, body, err)) return err;
    bool force = false;
    if (!bool_field(body, "force", force))
        return route_error_response(400, "force 必须是布尔值", "invalid_payload");
    Json payload = {{"hash", hash}};
    if (force) payload["force"] = true;
    return dispatch_web_write(deps, "skip_check_torrent", payload);
}

contracts::HttpResponse handle_precheck(const contracts::HttpRequest& req, const WebRouteDeps& deps) {
    contracts::HttpResponse err;
    if (!skip_check_enabled(deps, err)) return err;
    const Json body = parse_body(req.body);
    if (body.is_null())
        return route_error_response(400, "请求体必须是合法 JSON 对象", "invalid_json");
    if (body.contains("hashes") && !body.at("hashes").is_array())
        return route_error_response(400, "hashes 必须是数组", "invalid_payload");
    const auto hashes = precheck_hashes(body);
    if (hashes.empty())
        return route_error_response(400, "未提供任何 hash(预检目标不能为空)", "missing_hashes");
    if (hashes.size() > kMaxPrecheckHashes)
        return route_error_response(400, "hashes 数量超过上限(200)", "too_many_hashes");
    Json arr = Json::array();
    for (const auto& h : hashes) arr.push_back(h);
    return dispatch_web_write(deps, "skip_check_precheck", {{"hashes", arr}});
}

WebCommandProcessResult run_precheck_command(const contracts::WebCommand& cmd,
                                             const WebRouteDeps& deps) {
    WebCommandProcessResult outcome;
    if (!skip_check_enabled_cmd(deps, outcome)) return outcome;
    if (!deps.ops) {
        set_error(outcome, 503, "ops_unavailable", "跳检预检模块未接线"); return outcome;
    }
    const auto hashes = precheck_hashes(cmd.payload);
    if (hashes.empty()) return domain_validation_error("未提供任何 hash(预检目标不能为空)", "missing_hashes");
    if (hashes.size() > kMaxPrecheckHashes)
        return domain_validation_error("hashes 数量超过上限(200)", "too_many_hashes");
    Json results = Json::array(), summary = {{"ok", 0}, {"force", 0}, {"blocked", 0}};
    for (const auto& hash : hashes) {
        const auto pre = deps.ops->skip_check_precheck(hash);
        Json reasons = Json::array();
        for (const auto& r : pre.reasons)
            reasons.push_back({{"gate", r.gate}, {"cls", r.cls}, {"text", r.text}});
        results.push_back({{"hash", pre.hash}, {"name", pre.name},
                           {"cls", pre.cls}, {"reasons", std::move(reasons)}});
        if (summary.contains(pre.cls)) summary[pre.cls] = summary.at(pre.cls).get<int>() + 1;
    }
    outcome.result["truth"] = {{"results", std::move(results)}, {"summary", std::move(summary)}};
    return outcome;
}

contracts::HttpResponse handle_numeric_cmd(const contracts::HttpRequest& req,
                                           const WebRouteDeps& deps, const char* command, bool share) {
    std::string hash; Json body; contracts::HttpResponse err;
    if (!begin_cmd(req, deps, hash, body, err)) return err;
    Json payload = {{"hash", hash}};
    const auto invalid = [] { return route_error_response(400, "数值字段非法", "invalid_number"); };
    if (share && body.contains("ratio_limit") && !body.at("ratio_limit").is_null()) {
        const auto v = float_param(body, "ratio_limit");
        if (!v) return invalid();
        payload["ratio_limit"] = *v;
    }
    for (const char* key : share
                               ? std::vector<const char*>{"seeding_time_limit", "inactive_seeding_time_limit"}
                               : std::vector<const char*>{"up_limit", "dl_limit"}) {
        if (!body.contains(key) || body.at(key).is_null()) continue;
        const auto v = int_param(body, key);
        if (!v) return invalid();
        if (!share && *v < 0)
            return route_error_response(400, std::string(key) + " 不能为负数(0 = 不限速)", "negative_speed_limit");
        payload[key] = *v;
    }
    return dispatch_web_write(deps, command, payload);
}

contracts::HttpResponse handle_string_cmd(const contracts::HttpRequest& req, const WebRouteDeps& deps,
                                          const char* command, const char* field, bool allow_confirm = false) {
    std::string hash; Json body; contracts::HttpResponse err;
    if (!begin_cmd(req, deps, hash, body, err)) return err;
    std::string value; bool confirm = false;
    if (!string_field(body, field, value) || (allow_confirm && !bool_field(body, "confirm", confirm)))
        return route_error_response(400, "参数类型非法", "invalid_payload");
    Json payload = {{"hash", hash}, {field, value}};
    if (allow_confirm && confirm) payload["confirm"] = true;
    return dispatch_web_write(deps, command, payload);
}

bool payload_string(const Json& payload, const char* key, std::string& out, WebCommandProcessResult& outcome) {
    if (!payload.contains(key) || payload.at(key).is_null()) return true;
    if (!payload.at(key).is_string()) {
        outcome = domain_validation_error("参数类型非法", "invalid_payload"); return false;
    }
    out = payload.at(key).get<std::string>(); return true;
}
}  // namespace

bool is_active_download_state(const std::string& state) {
    if (state == "downloading") return true;
    if (state.size() <= 2 || state.compare(state.size() - 2, 2, "DL") != 0) return false;
    return state.rfind("paused", 0) != 0 && state.rfind("stopped", 0) != 0 &&
           state.rfind("checking", 0) != 0;
}

std::vector<std::string> snapshot_group_members(
    const contracts::Snapshot& snapshot, const std::string& hash,
    grouping::GroupingModule* grouping) {
    // 模块事实源: 该 hash 已登记到模块索引时, 成员以模块 groups_ 为准(真实 file_map 分组)。
    if (grouping) {
        if (const auto key = grouping->key_of_member(hash)) {
            return grouping->members_of_key(*key);
        }
    }
    // 回退: 模块缺位/未分配到该 hash(新种子到 assign 之间窗口) → 快照近似键分组, 保留既有行为。
    const auto record = snapshot.find(hash);
    if (!record) return {};
    const std::string key = group_key_of_record(*record);
    std::vector<std::string> members;
    for (const auto& item : snapshot) {
        if (group_key_of_record(item) == key) members.push_back(item.id);
    }
    return members;
}

bool same_group_mapping(const contracts::Snapshot& snapshot,
                        const std::string& lhs, const std::string& rhs,
                        grouping::GroupingModule* grouping) {
    // 模块事实源: 两侧都已登记且同键 → 同组; 一侧未登记回落快照近似比较。
    if (grouping) {
        const auto lk = grouping->key_of_member(lhs);
        const auto rk = grouping->key_of_member(rhs);
        if (lk && rk) return *lk == *rk;
        if (lk || rk) return false;  // 仅一侧在模块: 非同一模块组
    }
    const auto a = snapshot.find(lhs), b = snapshot.find(rhs);
    if (!a || !b) return false;
    return group_key_of_record(*a) == group_key_of_record(*b);
}

const std::set<std::string>& torrent_cmds_command_names() {
    static const std::set<std::string> names = {
        "pause_torrent", "resume_torrent", "reannounce_torrent", "delete_torrent",
        "recheck_torrent", "skip_check_torrent", "skip_check_precheck", "super_seeding",
        "force_start", "set_torrent_limits", "set_share_limits", "set_torrent_location",
        "rename_torrent", "queue_torrent", "set_auto_tmm"};
    return names;
}

WebCommandProcessResult execute_torrent_cmds_command(
    const contracts::WebCommand& command, const WebRouteDeps& deps) {
    WebCommandProcessResult outcome;
    const auto& type = command.type;
    const auto& payload = command.payload;
    if (!torrent_cmds_command_names().count(type))
        return domain_validation_error("暂不支持的 Web 命令类型: " + type, "unsupported_command");
    if (!deps.qb || !deps.store) { set_error(outcome, 503, "qb_unavailable", "qB 未连接"); return outcome; }
    if (!payload.is_object())
        return domain_validation_error("payload 必须是 JSON 对象", "invalid_payload");
    if (type == "skip_check_precheck") return run_precheck_command(command, deps);
    std::string hash;
    if (!payload_string(payload, "hash", hash, outcome)) return outcome;
    if (hash.empty()) return domain_validation_error("缺少种子哈希参数", "missing_hash");
    if (!deps.store->find(hash)) {
        set_error(outcome, 404, "torrent_not_found", "种子不存在或已被删除"); return outcome;
    }
    auto get_bool = [&](const char* key, bool& out) -> bool {
        if (!payload.contains(key) || payload.at(key).is_null()) return true;
        if (!payload.at(key).is_boolean()) {
            outcome = domain_validation_error("参数类型非法", "invalid_payload"); return false;
        }
        out = payload.at(key).get<bool>(); return true;
    };
    try {
        if (type == "pause_torrent") deps.qb->pause_torrents({hash});
        else if (type == "resume_torrent") deps.qb->resume_torrents({hash});
        else if (type == "reannounce_torrent") deps.qb->reannounce({hash});
        else if (type == "recheck_torrent") deps.qb->recheck({hash});
        else if (type == "delete_torrent") {
            bool delete_files = false;
            if (!get_bool("delete_files", delete_files)) return outcome;
            if (delete_files) {
                std::string code, detail;
                if (!delete_files_allowed(deps, hash, code, detail)) {
                    set_error(outcome, code == "write_gate_unavailable" ? 503 : 400, code, detail);
                    return outcome;
                }
            }
            // 单发删除: 守卫展开在途成员后走写动作端口; receipt 非 ok 502; writes 未接线回退直连 qB。
            std::vector<std::string> targets = {hash};
            if (deps.relocate) targets = deps.relocate->expand_delete_hashes(targets, delete_files);
            contracts::WriteReceipt receipt;
            if (deps.writes) receipt = deps.writes->delete_torrents(targets, delete_files, false);
            else {
                deps.qb->delete_torrents(targets, delete_files);
                receipt.status = "ok";
            }
            if (!receipt.ok()) {
                set_error(outcome, 502, "qb_command_failed",
                          contracts::ErrorEventRing::sanitize(receipt.detail));
                return outcome;
            }
            outcome.result["delete_files"] = delete_files;
        } else if (type == "skip_check_torrent") {
            if (!skip_check_enabled_cmd(deps, outcome)) return outcome;
            if (!deps.ops) { set_error(outcome, 503, "ops_unavailable", "跳检模块未接线"); return outcome; }
            bool force = false;
            if (!get_bool("force", force)) return outcome;
            ops::SkipCheckRequest req; req.source = "web"; req.force = force;
            const auto out = deps.ops->submit_skip(hash, req);
            if (out.ok) {
                outcome.result["truth"] = {{"hash", hash}, {"queued", true}, {"phase", out.phase}};
                return outcome;
            }
            Json reasons = Json::array();
            for (const auto& r : out.reasons)
                reasons.push_back({{"gate", r.gate}, {"cls", r.cls}, {"text", r.text}});
            set_error(outcome, 400, out.skipped ? "skip_check_skipped" : "skip_check_refused",
                      out.error.empty() ? "跳检被闸门拒绝" : out.error);
            outcome.result["truth"] = {{"hash", hash}, {"reasons", std::move(reasons)}};
            return outcome;
        } else if (type == "super_seeding" || type == "force_start" || type == "set_auto_tmm") {
            bool enable = false;
            if (!get_bool("enable", enable)) return outcome;
            if (type == "super_seeding") deps.qb->set_super_seeding({hash}, enable);
            else if (type == "force_start") deps.qb->toggle_force_start({hash}, enable);
            else deps.qb->set_auto_tmm({hash}, enable);
        } else if (type == "set_torrent_limits" || type == "set_share_limits") {
            const bool share = type == "set_share_limits";
            double ratio = -2.0; std::int64_t seeding = -2, inactive = -2;
            if (share && payload.contains("ratio_limit") && !payload.at("ratio_limit").is_null()) {
                const auto v = float_param(payload, "ratio_limit");
                if (!v) return domain_validation_error("数值字段非法", "invalid_number");
                ratio = *v;
            }
            for (const char* key : share
                                       ? std::vector<const char*>{"seeding_time_limit", "inactive_seeding_time_limit"}
                                       : std::vector<const char*>{"up_limit", "dl_limit"}) {
                if (!payload.contains(key) || payload.at(key).is_null()) continue;
                const auto v = int_param(payload, key);
                if (!v) return domain_validation_error("数值字段非法", "invalid_number");
                if (!share && *v < 0)
                    return domain_validation_error(std::string(key) + " 不能为负数(0 = 不限速)", "invalid_number");
                const std::string name(key);
                if (name == "up_limit") deps.qb->set_upload_limit({hash}, *v);
                else if (name == "dl_limit") deps.qb->set_download_limit({hash}, *v);
                else if (name == "seeding_time_limit") seeding = *v;
                else inactive = *v;
            }
            if (share) deps.qb->set_share_limits({hash}, ratio, seeding, inactive, "Default", "Default");
        } else if (type == "set_torrent_location" || type == "rename_torrent" || type == "queue_torrent") {
            const char* field = type == "set_torrent_location" ? "location"
                                : type == "rename_torrent" ? "name" : "action";
            std::string value;
            if (!payload_string(payload, field, value, outcome)) return outcome;
            if (value.empty())
                return domain_validation_error(std::string(field) == "name" ? "重命名名称不能为空" : field, "missing_field");
            auto cfg = current_config(deps);
            if (type == "set_torrent_location" && cfg && cfg->relocate.enabled) {
                if (!deps.relocate) {
                    set_error(outcome, 503, "relocate_unavailable", "迁移模块未接线");
                    return outcome;
                }
                bool confirm = false;
                if (!bool_field(payload, "confirm", confirm)) {
                    set_error(outcome, 400, "invalid_payload", "confirm 必须是布尔值");
                    return outcome;
                }
                relocate::RelocateRequest req;
                req.hashes = {hash}; req.target = value; req.confirm = confirm;
                const auto moved = deps.relocate->execute(req);
                if (moved.ok) {
                    outcome.result["truth"] = {{"job_id", moved.job_id}, {"status", moved.status}, {"message", moved.message}};
                    return outcome;
                }
                int status = moved.code == "port_missing" ? 503
                    : moved.code == "move_failed" || moved.code == "set_location_failed" ? 502 : 400;
                set_error(outcome, status, moved.code, moved.message);
                return outcome;
            }
            if (type == "queue_torrent" && value != "top" && value != "up" && value != "down" && value != "bottom")
                return domain_validation_error("未知队列动作: " + value + "(可选 top/up/down/bottom)", "invalid_queue_action");
            if (type == "set_torrent_location") deps.qb->set_location({hash}, value);
            else if (type == "rename_torrent") deps.qb->rename(hash, value);
            else deps.qb->queue({hash}, value);
        }
    } catch (const std::exception& e) {
        set_error(outcome, 502, "qb_command_failed", contracts::ErrorEventRing::sanitize(e.what()));
    } catch (...) {
        set_error(outcome, 502, "qb_command_failed", "qB command failed");
    }
    return outcome;
}

void register_torrent_cmds_routes(WebRouteDispatcher& dispatcher) {
    dispatcher.add("POST", "/api/torrents/skip-check/precheck", handle_precheck);
    dispatcher.add("POST", R"(/api/torrents/([^/]+)/delete)", handle_delete, true);
    dispatcher.add("POST", R"(/api/torrents/([^/]+)/skip-check)", handle_skip_check, true);
    for (const auto& [action, command, shape, field, confirm] :
         std::vector<std::tuple<const char*, const char*, int, const char*, bool>>{
             {"pause", "pause_torrent", 0, "", false}, {"resume", "resume_torrent", 0, "", false},
             {"reannounce", "reannounce_torrent", 0, "", false}, {"recheck", "recheck_torrent", 0, "", false},
             {"super-seeding", "super_seeding", 1, "", false}, {"force-start", "force_start", 1, "", false},
             {"auto-tmm", "set_auto_tmm", 1, "", false}, {"limits", "set_torrent_limits", 2, "", false},
             {"share-limits", "set_share_limits", 3, "", false}, {"location", "set_torrent_location", 4, "location", true},
             {"rename", "rename_torrent", 4, "name", false}, {"queue", "queue_torrent", 4, "action", false}}) {
        dispatcher.add("POST", std::string(R"(/api/torrents/([^/]+)/)") + action,
                       [command, shape, field, confirm](const auto& req, const auto& deps) {
                           std::string hash; Json body; contracts::HttpResponse err;
                           if (shape == 0 && !require_torrent_param(req, deps, hash, err)) return err;
                           if (shape >= 1 && !begin_cmd(req, deps, hash, body, err)) return err;
                           if (shape == 0) return dispatch_web_write(deps, command, {{"hash", hash}});
                           if (shape == 1) {
                               bool enable = false;
                               if (!bool_field(body, "enable", enable))
                                   return route_error_response(400, "enable 必须是布尔值", "invalid_payload");
                               return dispatch_web_write(deps, command, {{"hash", hash}, {"enable", enable}});
                           }
                           if (shape == 2 || shape == 3) return handle_numeric_cmd(req, deps, command, shape == 3);
                           return handle_string_cmd(req, deps, command, field, confirm);
                       }, true);
    }
}
}  // namespace auto_qb::app
