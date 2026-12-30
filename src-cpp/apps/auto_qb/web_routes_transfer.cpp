#include "web_routes.hpp"

#include <algorithm>
#include <cctype>
#include <set>
#include <string>
#include <vector>

#include "auto_qb/platform/logging.hpp"
#include "auto_qb/transfer/module.hpp"

namespace auto_qb::app {
namespace {

using Json = contracts::WebJson;
using HttpResponse = contracts::HttpResponse;

// Failure reasons recorded by the transfer module can embed adapter/downstream
// exception text (e.what()).  That raw text goes to the error trail only; the
// HTTP result carries a normalized failure category derived from the result
// code, mirroring probe_target's handling.
std::string normalized_failure_reason(const transfer::TransferResult& result) {
    const std::string& code = result.code;
    if (code == transfer::kCodeSourceReadFailed) return "源种子不存在或尚未同步";
    if (code == transfer::kCodeExportFailed) return "导出 .torrent 失败";
    if (code == transfer::kCodeAuthFailed) return "目标认证失败, 请检查目标凭证";
    if (code == transfer::kCodeAddFailed) return "目标添加失败";
    if (code == transfer::kCodeTargetUnavailable) return "目标连接失败, 请检查目标地址";
    if (code == transfer::kCodeVerifyTimeout) return "目标验证超时, 保守保留源种子";
    if (code == transfer::kCodeVerifyUnsupported) return "目标验证不被支持";
    if (code == transfer::kCodeTargetError) return "目标返回错误";
    if (code == transfer::kCodeSourceDeleteFailed) return "源删除未完成, 源种子已保留";
    if (code == transfer::kCodeBlockedState) return "种子状态被规则阻断";
    if (code == transfer::kCodeMissingFiles) return "种子缺少文件";
    if (code == transfer::kCodeDuplicate) return "目标已存在";
    return "转移失败";
}

std::string trim(std::string s) {
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.back()))) s.pop_back();
    return s;
}

// Python `body: dict | None = None`: empty/null -> {}, array/scalar -> 422, bad JSON -> 400.
bool request_body(const std::string& raw, Json& body, HttpResponse& error) {
    if (raw.empty()) { body = Json::object(); return true; }
    Json parsed;
    try { parsed = Json::parse(raw); }
    catch (const std::exception&) {
        error = route_error_response(400, "请求体必须是合法 JSON 对象", "invalid_json");
        return false;
    }
    if (parsed.is_null()) { body = Json::object(); return true; }
    if (!parsed.is_object()) {
        error = route_error_response(422, "请求体必须是 JSON 对象", "invalid_body");
        return false;
    }
    body = std::move(parsed);
    return true;
}

WebCommandProcessResult cmd_fail(int status, const std::string& detail, const std::string& code) {
    WebCommandProcessResult out;
    out.http_status = status;
    out.error = detail;
    out.error_code = code;
    out.result = {{"detail", detail}, {"http_status", status}, {"error_code", code}, {"ok", false}};
    return out;
}

// Dedupe stripped hashes preserving request order (Python dict-style order).
std::vector<std::string> clean_hashes(const Json& body, bool& bad) {
    bad = false;
    std::vector<std::string> out;
    if (!body.contains("hashes") || !body.at("hashes").is_array()) { bad = true; return out; }
    std::set<std::string> seen;
    for (const auto& item : body.at("hashes")) {
        if (!item.is_string()) { bad = true; return out; }
        std::string hash = trim(item.get<std::string>());
        if (!hash.empty() && seen.insert(hash).second) out.push_back(hash);
    }
    return out;
}

// Route-layer target precheck.  `require_enabled` mirrors Python `_find_target`:
// run requires the target to exist and be enabled; test only requires existence.
bool find_target(const WebRouteDeps& deps, const std::string& target_id,
                 bool require_enabled, HttpResponse& error) {
    const auto cfg = current_config(deps);
    if (cfg) {
        for (const auto& target : cfg->web.transfer.targets) {
            if (trim(target.name) != target_id) continue;
            if (require_enabled && !target.enabled) {
                error = route_error_response(400, "转移目标存在但未启用: " + target_id,
                                             "transfer_target_unavailable");
                return false;
            }
            return true;
        }
    }
    error = route_error_response(400, "转移目标不存在: " + target_id,
                                 "transfer_target_unavailable");
    return false;
}

}  // namespace

const std::set<std::string>& transfer_command_names() {
    static const std::set<std::string> names = {"transfer_run", "transfer_test"};
    return names;
}

WebCommandProcessResult execute_transfer_command(
    const contracts::WebCommand& command, const WebRouteDeps& deps) {
    const auto& type = command.type;
    const auto& payload = command.payload;
    if (!payload.is_object()) return domain_validation_error("payload 必须是 JSON 对象", "invalid_payload");

    std::string target_id;
    if (!string_field(payload, "target_id", target_id))
        return domain_validation_error("target_id 必须是字符串", "invalid_transfer_target");
    target_id = trim(target_id);
    if (target_id.empty())
        return domain_validation_error("target_id 不能为空", "invalid_transfer_target");

    if (!deps.transfer)
        return cmd_fail(501, "transfer 模块未接线到 Web 命令执行器", "transfer_unavailable");

    if (type == "transfer_test") {
        const auto probe = deps.transfer->probe_target(target_id);
        if (!probe.first) return cmd_fail(400, probe.second, "transfer_target_unavailable");
        WebCommandProcessResult out;
        out.result = {{"info", probe.second}, {"target", target_id}, {"ok", true}};
        return out;
    }

    if (type == "transfer_run") {
        bool bad = false;
        const std::vector<std::string> hashes = clean_hashes(payload, bad);
        if (bad || hashes.empty())
            return domain_validation_error("hashes 必须是非空字符串数组", "invalid_transfer_hashes");

        bool keep_source = false;
        if (!bool_field(payload, "keep_source", keep_source))
            return domain_validation_error("keep_source 必须是布尔值", "invalid_payload");

        std::string target_error;
        if (!deps.transfer->resolve_target(target_id, true, &target_error))
            return cmd_fail(400, target_error, "transfer_target_unavailable");

        const auto batch = deps.transfer->run_batch(target_id, hashes, keep_source, false, 0.0);
        if (batch.status == "error") {
            return cmd_fail(502, batch.error.empty() ? "转移批次执行失败" : batch.error,
                            "transfer_batch_failed");
        }

        Json results = Json::array();
        for (const auto& result : batch.results) {
            std::string reason = result.reason;
            if (result.status == transfer::kStatusFailed) {
                // Keep the raw adapter/downstream text out of the response body;
                // record it on the error trail and return the category instead.
                platform::log_error("transfer run result [" + result.code + "] hash=" +
                                    result.hash + ": " + result.reason);
                reason = normalized_failure_reason(result);
            }
            results.push_back({{"hash", result.hash},
                               {"status", result.status},
                               {"reason", reason}});
        }
        WebCommandProcessResult out;
        out.result = {{"results", std::move(results)},
                      {"summary", {{"success", batch.summary.success},
                                   {"skipped", batch.summary.skipped},
                                   {"failed", batch.summary.failed}}},
                      {"target", batch.target_name},
                      {"status", batch.status},
                      {"ok", true}};
        return out;
    }

    return domain_validation_error("暂不支持的 Web 命令类型: " + type, "unsupported_command");
}

void register_transfer_routes(WebRouteDispatcher& dispatcher) {
    dispatcher.add("POST", "/api/transfer/run",
                   [](const contracts::HttpRequest& request, const WebRouteDeps& deps) {
                       Json body;
                       HttpResponse error;
                       if (!request_body(request.body, body, error)) return error;

                       std::string target_id;
                       if (!string_field(body, "target_id", target_id))
                           return route_error_response(400, "target_id 必须是字符串",
                                                       "invalid_transfer_target");
                       target_id = trim(target_id);
                       if (target_id.empty())
                           return route_error_response(400, "target_id 不能为空",
                                                       "invalid_transfer_target");

                       bool bad = false;
                       const std::vector<std::string> hashes = clean_hashes(body, bad);
                       if (bad || hashes.empty())
                           return route_error_response(400, "hashes 必须是非空字符串数组",
                                                       "invalid_transfer_hashes");

                       if (!find_target(deps, target_id, true, error)) return error;

                       bool keep_source = false;
                       if (!bool_field(body, "keep_source", keep_source))
                           return route_error_response(400, "keep_source 必须是布尔值",
                                                       "invalid_payload");

                       return dispatch_web_write(deps, "transfer_run",
                                                 {{"target_id", target_id},
                                                  {"hashes", hashes},
                                                  {"keep_source", keep_source}});
                   });

    dispatcher.add("POST", "/api/transfer/test",
                   [](const contracts::HttpRequest& request, const WebRouteDeps& deps) {
                       Json body;
                       HttpResponse error;
                       if (!request_body(request.body, body, error)) return error;

                       std::string target_id;
                       if (!string_field(body, "target_id", target_id))
                           return route_error_response(400, "target_id 必须是字符串",
                                                       "invalid_transfer_target");
                       target_id = trim(target_id);
                       if (target_id.empty())
                           return route_error_response(400, "target_id 不能为空",
                                                       "invalid_transfer_target");

                       if (!find_target(deps, target_id, false, error)) return error;

                       return dispatch_web_write(deps, "transfer_test",
                                                 {{"target_id", target_id}});
                   });
}

}  // namespace auto_qb::app
