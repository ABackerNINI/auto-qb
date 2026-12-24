#pragma once

#include <memory>
#include <string>

namespace auto_qb::state_ledger {
class StateLedger;
}

namespace auto_qb::speed_policy {
class SpeedCurveStateSlice;
}

namespace auto_qb::fuse {
class FuseStateSlice;
}

namespace auto_qb::app {

int run_app(int argc, char** argv);

std::unique_ptr<speed_policy::SpeedCurveStateSlice> make_speed_curve_slice(
    state_ledger::StateLedger& ledger);

std::unique_ptr<fuse::FuseStateSlice> make_fuse_state_slice(
    state_ledger::StateLedger& ledger);

}  // namespace auto_qb::app