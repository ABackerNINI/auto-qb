#pragma once

#include <chrono>
#include <cstdint>
#include <functional>
#include <memory>
#include <optional>
#include <string>

#include <nlohmann/json.hpp>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/types.hpp"

namespace auto_qb::contracts {

using WebJson = nlohmann::ordered_json;

struct WebCommand {
    std::string id;
    std::string type;
    WebJson payload;
    double enqueued_at = 0.0;
};

struct WebCommandResult {
    std::string id;
    std::string status = "completed";  // queued | pending | completed | failed
    WebJson result;
    std::string error;
    double updated_at = 0.0;
};

// One published state for one /api/state request (plan cpp-acceptance-perf
// B1): the DOM of state_snapshot() together with the typed store rows that
// DOM was derived from.  Both halves come from one store snapshot, so rows
// serialized from `rows` are exactly the rows `snapshot` describes and the
// delta tracker (typed rows in batch 5) stays on the same
// generation as the direct writer.  `rows` is nullptr for read models that
// publish no typed rows.
struct WebStateView {
    WebJson snapshot;
    std::shared_ptr<const Snapshot> rows;
};

// HTTP threads only read immutable published views. The main loop owns the
// mutable domain state and publishes a complete JSON snapshot.
class WebReadModelPort {
public:
    virtual ~WebReadModelPort() = default;
    virtual WebJson state_snapshot() = 0;
    virtual WebJson public_config() = 0;
    virtual WebJson config_tree() = 0;
    virtual WebJson system_info() = 0;

    // The state behind one /api/state request.  The default serves the DOM
    // only (synthetic models are static and publish no typed rows); a read
    // model backed by a live store overrides it to pin one store snapshot
    // for both halves, so a concurrent publish can never put the tracker's
    // baseline and the serialized rows on different generations.
    virtual WebStateView state_view() { return {state_snapshot(), nullptr}; }

    // Light view for the non-state routes (B4): a snapshot without the
    // per-seed 49-field torrent DOM rows, plus the typed records.  The
    // default keeps the DOM-only state_snapshot() for synthetic models.
    virtual WebStateView state_light_view() {
        return {state_snapshot(), nullptr};
    }

    // Monotonic group/state revision used by HTTP caching and delta windows.
    // Implementations without a domain revision can return 0; the WebUI then
    // derives a revision from the published JSON when possible.
    virtual std::int64_t state_revision() { return 0; }

    // Explicitly invalidates a cached revision after a local command mutates
    // domain state without a qB sync revision increment.
    virtual void invalidate_state() {}

    // Hot-reloaded configuration can update read models without reconstructing
    // the torrent/sync dependencies.
    virtual void set_config(std::shared_ptr<const ConfigView>) {}
};

// Commands are encoded on HTTP threads and consumed by the main loop.
class WebCommandPort {
public:
    virtual ~WebCommandPort() = default;
    virtual std::string submit(const std::string& type,
                               const WebJson& payload,
                               double now = 0.0) = 0;
    virtual std::optional<WebCommand> take_pending() = 0;
    virtual void complete(const std::string& id,
                          const WebJson& result,
                          const std::string& error = {},
                          double now = 0.0) = 0;
    virtual WebCommandResult result_for(const std::string& id) const = 0;
    // Blocks until the receipt is terminal or deadline passes, avoiding busy
    // polling on HTTP worker threads.
    virtual bool wait_for(const std::string& id,
                          std::chrono::steady_clock::time_point deadline,
                          WebCommandResult& out) const;
    // Cancels only a still-queued command; returns false for an in-flight
    // command whose real completion must not be discarded.
    virtual bool cancel(const std::string& id,
                        const std::string& error = {},
                        const std::string& error_code = "command_timeout",
                        int http_status = 504) = 0;
};

}  // namespace auto_qb::contracts
