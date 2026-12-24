#pragma once

#include <string>

#include "auto_qb/contracts/stages.hpp"

namespace auto_qb::traffic_monitor {

class TrafficMonitorModule : public contracts::StageVisitor {
public:
    static const char* module_name();
};

}  // namespace auto_qb::traffic_monitor
