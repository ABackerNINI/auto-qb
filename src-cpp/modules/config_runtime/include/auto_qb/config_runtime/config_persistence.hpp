#pragma once

#include <cstdint>
#include <filesystem>
#include <functional>
#include <string>
#include <vector>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/platform/yaml.hpp"

namespace auto_qb::config_runtime {

struct MaskRestoreResult {
    bool ok = true;
    std::vector<std::string> missing;
};

struct ConfigWriteResult {
    bool ok = true;
    std::string error;
    std::string error_code = "config_write_failed";
    int http_status = 500;
    std::filesystem::path config_path;
    std::filesystem::path backup_path;
    std::filesystem::path temp_path;
    bool backup_created = false;
    platform::Json written;
    ConfigLoadResult reloaded;
};

// Deep-merges overlay into base. Objects merge recursively; arrays and
// scalars are replaced. A JSON null deletes the corresponding base key.
platform::Json merge_config_documents(const platform::Json& base,
                                      const platform::Json& overlay);

// Restores masked secrets and URL userinfo from old_tree.  Sensitive scalar
// values use the Python "********" sentinel.  C++ also redacts credentials in
// arbitrary URLs, so a URL whose non-authority identity is unchanged gets the
// old userinfo back.  Unresolvable sentinels are reported instead of being
// written.
MaskRestoreResult restore_masked_values(platform::Json& tree,
                                        const platform::Json& old_tree);

std::string config_backup_path(const std::string& config_path,
                               const std::string& data_dir);

// Validates the final tree through the same YAML loader used at startup, backs
// up the old file, atomically replaces it, then reloads it from disk.  A failed
// post-write reload attempts to restore the backup.
ConfigWriteResult write_config_document(
    const std::string& config_path,
    const std::string& data_dir,
    const platform::Json& tree);

// Atomic binary file replacement.  The temporary file is created in the same
// directory, flushed and fsynced before rename.  Windows rename retries through
// the short sharing/antivirus lock window.
void atomic_write_file(const std::filesystem::path& path,
                       const std::string& contents,
                       std::error_code* error = nullptr);

}  // namespace auto_qb::config_runtime
