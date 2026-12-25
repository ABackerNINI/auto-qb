#pragma once

// The ring is a contracts-level thread-safe snapshot primitive so the WebUI
// module does not need to link the platform implementation library.
#include "auto_qb/contracts/error_event_ring.hpp"

namespace auto_qb::platform {

using ErrorEvent = contracts::ErrorEvent;
using ErrorEventRing = contracts::ErrorEventRing;

}  // namespace auto_qb::platform
