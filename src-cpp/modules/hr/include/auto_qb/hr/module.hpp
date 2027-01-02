#pragma once

#include <filesystem>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/hr/model.hpp"
#include "auto_qb/hr/resolve.hpp"

namespace auto_qb::hr {

class HrModule : public contracts::StageVisitor, public contracts::HrPort {
public:
    using Clock = std::function<double()>;
    using ConfigProvider = std::function<std::shared_ptr<const contracts::ConfigView>()>;

    HrModule() = default;
    HrModule(ConfigProvider config, std::string data_dir = "", Clock clock = {});

    static const char* module_name();
    static contracts::ConfigClaim config_claim() {
        // hr_check 为站点核实配置; trackers 的 X.hr_check 绑定派生也由本模块消费
        // （对齐 Python hr 模块 sections() == ("hr_check", "trackers")）。
        return {module_name(), {"hr_check", "trackers"}};
    }

    // 兼容现有 auto-qb-data 布局：shared_dir 非空优先，否则 data_dir + /hr
    std::filesystem::path hr_data_dir() const;

    // HrPort 实现
    bool confirm_empty(const std::string& site) override;
    bool refresh(const std::vector<std::string>& sites) override;
    std::vector<contracts::HrSiteStatusView> site_statuses() const override;
    std::optional<contracts::HrSiteStatusView> site_status(const std::string& site) const override;
    std::vector<contracts::HrHistoryEventView> history(const std::string& site, std::size_t limit) const override;
    // 最近一次写盘只读退化原因（取不到锁/陈旧锁回收失败/revision 冲突等）；正常写入后清空。
    std::string readonly_reason() const override { return readonly_reason_; }

    // 运行态：refresh 只置 force 旗标，不直接写站点文件/不抓取。
    [[nodiscard]] bool force_requested(const std::string& site) const;
    [[nodiscard]] std::size_t pending_refresh_count() const { return force_requests_.size(); }
    void clear_force_requests() { force_requests_.clear(); }

    // 构造只读视图（不写盘）
    contracts::HrSiteStatusView build_view(const std::string& site,
                                           const contracts::HrSiteCheckConfigView& site_conf,
                                           const HrSiteData& data, bool enabled, double now) const;

    // 不可变判定视图快照(只读, 不写盘): 每个 enabled 绑定站点的文件只读一次,
    // 按 tracker 条目名建索引; 供读模型/详情路径做站点侧 HR 判定。
    std::shared_ptr<const std::map<std::string, HrSiteView>> site_views() const;

private:
    std::shared_ptr<const contracts::HrCheckConfigView> hr_config() const;
    std::string base_dir() const;
    double now() const;

    ConfigProvider config_;
    std::string data_dir_;
    Clock clock_;
    std::map<std::string, double> force_requests_;
    std::string readonly_reason_;
};

}  // namespace auto_qb::hr