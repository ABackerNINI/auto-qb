#pragma once

#include <chrono>
#include <map>
#include <string>

#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/rule_parsing.hpp"
#include "auto_qb/grouping/module.hpp"
#include "auto_qb/ops/module.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/relocate/module.hpp"
#include "auto_qb/rules/rule_engine.hpp"

namespace auto_qb::app {

// 生产组合根的 OpsPort 适配器：把 RuleEngine 的 checking 动作接到 OpsModule 的跳检/全检入口。
// 之前 app.cpp 从未调用 RuleEngine::set_ports，导致 checking 动作恒 Failed("OpsPort 未接入")。
// 决策链遵循 Python rules/actions/checking.py：跨规则同日去重 → 决策链 0(暂停中未完成) →
// 失败冷却 0.5 → 有/无参考分段 enabled/mode/auto_start → 跳检/全检执行。
// 说明：组内参考种子的判定（basic_check + verified_references）依赖分组快照，本端口未接入
// 分组视图，故由 request.params["has_reference"] 显式传入，缺省按「无参考」保守选用 without_reference 段。
class RuleCheckingOpsPort final : public contracts::OpsPort {
public:
    RuleCheckingOpsPort(qb_client::QbClient& qb, ops::OpsModule& module,
                        contracts::TorrentReadModel& store)
        : qb_(qb), module_(module), store_(store) {}

    contracts::RuleActionOutcome run_action(const contracts::RuleActionRequest& request) override {
        if (request.action != "checking") return {};
        if (request.dry_run) {
            return {contracts::RuleActionStatus::Ok, "checking 决策链 dry_run"};
        }
        if (request.hash.empty()) {
            return {contracts::RuleActionStatus::Failed, "checking 缺少种子 hash"};
        }
        const auto torrent = store_.find(request.hash);
        if (!torrent) {
            return {contracts::RuleActionStatus::Skipped, "种子已不在快照"};
        }
        // Python CheckAction 决策链 0：仅「暂停中未完成」种子执行校验。
        const std::string& state = torrent->state;
        const bool stopped = state == "pausedUP" || state == "stoppedUP" ||
                             state == "pausedDL" || state == "stoppedDL";
        if (!stopped || torrent->progress >= 1.0) {
            return {contracts::RuleActionStatus::Skipped, "种子非暂停中未完成状态, 无需校验"};
        }
        // 跨规则同日去重（决策链 dedup，排最前）。
        if (module_.skip_checked_today(request.hash)) {
            return {contracts::RuleActionStatus::Skipped, "今日已跳检过该种子(跨规则去重)"};
        }
        const double cooldown = cooldown_seconds(request.params);
        const double now = std::chrono::duration<double>(
                               std::chrono::system_clock::now().time_since_epoch())
                               .count();
        if (module_.recheck_cooldown_remaining(request.hash, cooldown, now) > 0.0) {
            return {contracts::RuleActionStatus::Skipped, "校验失败冷却中, 窗口内不重复校验"};
        }
        // 决策链 2/3：有参考 -> with_reference 段；无参考 -> without_reference 段；段缺省即未启用。
        const bool has_reference = pick_bool(request.params, "has_reference", false);
        const std::string prefix = has_reference ? "with_reference." : "without_reference.";
        const std::string which = has_reference ? "有参考" : "无参考";
        if (!pick_bool(request.params, prefix + "enabled", false)) {
            std::string note;
            if (!has_reference && pick_bool(request.params, "with_reference.enabled", false)) {
                // C++ 规则引擎暂未接入 basic_check/verified_references 参考判定, 生产链路
                // has_reference 无填充源——with_reference 段配置不会生效, 运行期显式提示
                // 而非静默降级(配置期保持与 Python 校验镜像一致, 不拒绝该合法配置)。
                note = " (with_reference 段已配置, 但 C++ 规则引擎暂未接入 basic_check "
                       "参考判定, 本轮按无参考段执行)";
            }
            return {contracts::RuleActionStatus::Skipped, which + "校验段未启用" + note};
        }
        std::string mode = pick_str(request.params, prefix + "mode");
        if (mode.empty()) mode = "skip-checking";
        if (mode != "skip-checking" && mode != "full-checking") {
            return {contracts::RuleActionStatus::Failed, "checking mode 非法: " + mode};
        }
        const bool auto_start = pick_bool(request.params, prefix + "auto_start", false);
        if (mode == "full-checking") {
            // 决策链 0.5 的 3 次/日失败额度与冷却仅在提交点拦截；self_recheck_failed_today
            // mode-scoped 到 skip-checking，不阻 full-checking 这条唯一翻案路径。
            const auto permission = module_.check_recheck_allowed("rule", request.hash, cooldown, now);
            if (!permission.allowed) {
                return {contracts::RuleActionStatus::Skipped, permission.reason};
            }
            try {
                qb_.recheck({request.hash});
            } catch (const std::exception& e) {
                return {contracts::RuleActionStatus::Failed, std::string("提交全量校验失败: ") + e.what()};
            }
            return {contracts::RuleActionStatus::Ok, "full-checking 已提交"};
        }
        if (module_.self_recheck_failed_today(request.hash)) {
            return {contracts::RuleActionStatus::Skipped, "该种子今日校验失败, 不再跳检"};
        }
        ops::SkipCheckRequest skip_req;
        skip_req.source = "rule";
        skip_req.dry_run = false;
        skip_req.has_reference = has_reference;
        skip_req.auto_start = auto_start;
        const auto result = module_.skip_check(request.hash, skip_req);
        if (result.ok) {
            std::string message =
                result.result.empty() ? "skip-checking 已提交" : result.result;
            if (!result.warning.empty()) message += " (" + result.warning + ")";
            return {contracts::RuleActionStatus::Ok, message};
        }
        if (result.skipped) {
            return {contracts::RuleActionStatus::Skipped, result.result};
        }
        return {contracts::RuleActionStatus::Failed,
                result.error.empty() ? result.result : result.error};
    }

private:
    static std::string pick_str(const std::map<std::string, std::string>& params,
                                const std::string& key) {
        const auto it = params.find(key);
        return it == params.end() ? std::string() : it->second;
    }
    static bool pick_bool(const std::map<std::string, std::string>& params, const std::string& key,
                          bool fallback) {
        const auto raw = pick_str(params, key);
        if (raw.empty()) return fallback;
        bool value = fallback;
        return contracts::rule_parsing::parse_bool_text(raw, value) ? value : fallback;
    }
    static double cooldown_seconds(const std::map<std::string, std::string>& params) {
        const auto raw = pick_str(params, "recheck_fail_cooldown");
        const double seconds = contracts::rule_parsing::parse_time_seconds(raw);
        return seconds > 0.0 ? seconds : 3600.0;  // Python RECHECK_COOLDOWN_DEFAULT = 3600s
    }

    qb_client::QbClient& qb_;
    ops::OpsModule& module_;
    contracts::TorrentReadModel& store_;
};

// 生产端口装配单点：app.cpp 与装配测试共用，避免「组合根未接线」只在文档里可见。
// TransferModule 当前无对应规则动作、亦未实现 contracts::TransferPort，因此不注入空壳端口；
// MaintenancePort 不注入以保留 interval 规则的批量写路径（注入会绕过 batch_mode_）。
inline rules::RulePorts make_production_rule_ports(contracts::OpsPort& ops,
                                                   contracts::GroupingPort& grouping,
                                                   contracts::RelocatePort& relocate) {
    rules::RulePorts ports;
    ports.ops = &ops;
    ports.grouping = &grouping;
    ports.relocate = &relocate;
    return ports;
}

}  // namespace auto_qb::app
