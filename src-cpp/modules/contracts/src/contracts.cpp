#include "auto_qb/contracts/types.hpp"
#include "auto_qb/contracts/web_ports.hpp"

#include <thread>

namespace auto_qb::contracts {
// contracts is a header-dominated module; this anchor keeps it a real static target.
int contracts_module_anchor() { return 0; }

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
