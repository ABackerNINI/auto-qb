#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/types.hpp"
#include "auto_qb/contracts/web_ports.hpp"

#include <thread>

namespace auto_qb::contracts {
// contracts is a header-dominated module; this anchor keeps it a real static target.
int contracts_module_anchor() { return 0; }

void append_config_claims(WebJson& claimed, const ConfigClaim& claim) {
    if (!claimed.is_object()) claimed = WebJson::object();
    for (const std::string_view section : claim.sections) {
        std::string key(section);
        if (!claimed.contains(key) || !claimed.at(key).is_array()) {
            claimed[key] = WebJson::array();
        }
        claimed.at(key).push_back(std::string(claim.name));
    }
}

WebJson aggregate_config_claims(const std::vector<ConfigClaim>& claims) {
    WebJson claimed = WebJson::object();
    for (const auto& claim : claims) append_config_claims(claimed, claim);
    return claimed;
}

bool WebCommandPort::wait_for(const std::string& id,
                              std::chrono::steady_clock::time_point deadline,
                              WebCommandResult& out) const {
    while (true) {
        out = result_for(id);
        if (out.status == "completed" || out.status == "failed") return true;
        if (std::chrono::steady_clock::now() >= deadline) return false;
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
}
}  // namespace auto_qb::contracts
