#pragma once

#include <string>

#include "auto_qb/contracts/stages.hpp"

namespace auto_qb::speed_policy {

class SpeedPolicyModule : public contracts::StageVisitor {
public:
    static const char* module_name();
};

}  // namespace auto_qb::speed_policy
