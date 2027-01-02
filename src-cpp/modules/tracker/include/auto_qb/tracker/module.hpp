#pragma once

#include <string>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/stages.hpp"

namespace auto_qb::tracker {

// Mirrors auto_qb.infra.utils.match_tracker_confs: hostname exact-or-subdomain matching.
std::vector<std::string> tracker_hosts(const std::vector<std::string>& urls);
std::vector<contracts::TrackerConfigView> match_tracker_confs(
    const std::vector<contracts::TrackerConfigView>& trackers, const std::vector<std::string>& urls);

class TrackerModule : public contracts::StageVisitor {
public:
    static const char* module_name();
    static contracts::ConfigClaim config_claim() {
        return {module_name(), {"trackers"}};
    }
};

}  // namespace auto_qb::tracker