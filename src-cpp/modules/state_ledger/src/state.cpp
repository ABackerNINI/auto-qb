#include "auto_qb/state_ledger/state.hpp"

#include <array>
#include <stdexcept>
#include <string>

#include "auto_qb/platform/fs.hpp"

namespace auto_qb::state_ledger {

namespace {

constexpr int kCurrentSchemaVersion = 5;
constexpr std::array<const char*, 5> kShards = {"rules", "relocate", "torrents", "curve", "misc"};

std::string shard_for_key(const std::string& key) {
    if (key == "exec_history" || key == "rule_traces") return "rules";
    if (key == "relocate" || key == "relocate_state") return "relocate";
    if (key == "field_snapshots" || key == "recheck_fails" || key == "auto_categories" || key == "reannounce_ts" ||
        key == "ops_state") {
        return "torrents";
    }
    if (key == "speed_limit_curve") return "curve";
    return "misc";
}

Json parse_json_file(const std::filesystem::path& path) {
    const auto text = platform::read_text_file(path);
    return Json::parse(text);
}

bool safe_shard_filename(const std::string& file) {
    if (file.empty()) return false;
    if (file.find('/') != std::string::npos || file.find('\\') != std::string::npos) return false;
    if (file.find("..") != std::string::npos) return false;
    if (file == "." || file == "..") return false;
    return true;
}

}  // namespace

StateLedger::StateLedger(std::filesystem::path state_file)
    : state_file_(std::move(state_file)), shard_dir_(state_file_.string() + ".d") {}

bool StateLedger::load(std::string* error) {
    data_ = Json::object();
    schema_version_ = kCurrentSchemaVersion;
    const auto manifest_path = shard_dir_ / "manifest.json";
    if (!platform::file_exists(manifest_path)) {
        if (!std::filesystem::exists(shard_dir_)) {
            // Legacy pre-sharded single-file state: migrate it in memory; save() writes schema v5 shards.
            if (platform::file_exists(state_file_)) {
                try {
                    auto legacy = parse_json_file(state_file_);
                    if (!legacy.is_object()) {
                        if (error) *error = "legacy state is not an object: " + state_file_.string();
                        return false;
                    }
                    if (legacy.contains("schema_version") && legacy.at("schema_version").is_number_integer()) {
                        const int old = legacy.at("schema_version").get<int>();
                        if (old < 1) {
                            if (error) *error = "legacy state schema_version invalid: " + std::to_string(old);
                            return false;
                        }
                    }
                    legacy.erase("schema_version");
                    data_ = std::move(legacy);
                    schema_version_ = kCurrentSchemaVersion;
                } catch (const std::exception& e) {
                    if (error) *error = e.what();
                    return false;
                }
            }
            return true;
        }
        if (error) *error = "state manifest missing: " + manifest_path.string();
        return false;
    }
    try {
        const auto manifest = parse_json_file(manifest_path);
        if (!manifest.is_object()) {
            if (error) *error = "state manifest invalid: not an object";
            return false;
        }
        if (manifest.contains("schema_version")) {
            if (!manifest.at("schema_version").is_number_integer()) {
                if (error) *error = "state manifest invalid: schema_version";
                return false;
            }
            const int old = manifest.at("schema_version").get<int>();
            if (old < 1) {
                if (error) *error = "state manifest invalid: schema_version";
                return false;
            }
            // Older sharded schemas (v1-v4) are accepted and upgraded on next save.
            schema_version_ = kCurrentSchemaVersion;
        }
        if (!manifest.contains("shards") || !manifest.at("shards").is_object()) {
            if (error) *error = "state manifest invalid: missing shards";
            return false;
        }
        for (auto it = manifest.at("shards").begin(); it != manifest.at("shards").end(); ++it) {
            if (!it.value().is_object() || !it.value().contains("file") || !it.value().at("file").is_string()) {
                if (error) *error = "state manifest invalid: shard entry " + it.key();
                return false;
            }
            const auto file = it.value().at("file").get<std::string>();
            if (!safe_shard_filename(file)) {
                if (error) *error = "state manifest invalid shard file: " + file;
                return false;
            }
            const auto path = shard_dir_ / file;
            // A manifest that references a shard must have it: silently skipping would erase data on save.
            if (!platform::file_exists(path)) {
                if (error) *error = "state shard missing: " + path.string();
                return false;
            }
            const auto shard = parse_json_file(path);
            if (!shard.is_object()) {
                if (error) *error = "state shard is not an object: " + path.string();
                return false;
            }
            for (auto kv = shard.begin(); kv != shard.end(); ++kv) data_[kv.key()] = kv.value();
        }
        return true;
    } catch (const std::exception& e) {
        if (error) *error = e.what();
        return false;
    }
}

void StateLedger::save() const {
    platform::ensure_directory(shard_dir_);
    Json shards = Json::object();
    for (const auto* name : kShards) shards[name] = Json::object();
    for (auto it = data_.begin(); it != data_.end(); ++it) {
        if (it.key() == "schema_version") continue;
        shards[shard_for_key(it.key())][it.key()] = it.value();
    }
    Json manifest = Json{{"schema_version", kCurrentSchemaVersion}, {"shards", Json::object()}};
    for (const auto* name : kShards) {
        const std::string file = std::string(name) + ".v2.json";
        platform::atomic_write_file(shard_dir_ / file, shards[name].dump(2) + "\n");
        manifest["shards"][name] = Json{{"file", file}};
    }
    platform::atomic_write_file(shard_dir_ / "manifest.json", manifest.dump(2) + "\n");
}

}  // namespace auto_qb::state_ledger