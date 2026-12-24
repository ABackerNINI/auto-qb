#pragma once

#include <filesystem>
#include <string>

#include "auto_qb/platform/yaml.hpp"

namespace auto_qb::state_ledger {

using platform::Json;

class StateLedger {
public:
    explicit StateLedger(std::filesystem::path state_file);

    // Missing directory is a valid empty state. Corrupt/missing manifest returns false with error.
    bool load(std::string* error = nullptr);
    void save() const;

    [[nodiscard]] Json& data() { return data_; }
    [[nodiscard]] const Json& data() const { return data_; }
    [[nodiscard]] const std::filesystem::path& shard_dir() const { return shard_dir_; }
    [[nodiscard]] int schema_version() const { return schema_version_; }

private:
    std::filesystem::path state_file_;
    std::filesystem::path shard_dir_;
    Json data_ = Json::object();
    int schema_version_ = 5;
};

}  // namespace auto_qb::state_ledger