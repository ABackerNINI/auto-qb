#include "auto_qb/config_runtime/config_persistence.hpp"

#include <atomic>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <sstream>
#include <stdexcept>
#include <thread>
#include <unordered_map>

#if defined(_WIN32)
#include <fcntl.h>
#include <io.h>
#include <process.h>
#include <sys/stat.h>
#else
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace auto_qb::config_runtime {
namespace {

using platform::Json;
namespace fs = std::filesystem;

std::mutex g_write_mutex;
std::atomic<unsigned long long> g_temp_counter{0};

bool masked_url_identity(const std::string& submitted,
                         const std::string& old_value,
                         std::string& restored) {
    static const std::string kSchemeMarker = "://";
    const auto scheme_pos = submitted.find(kSchemeMarker);
    const auto old_scheme_pos = old_value.find(kSchemeMarker);
    if (scheme_pos == std::string::npos ||
        old_scheme_pos == std::string::npos ||
        submitted.compare(0, scheme_pos, old_value, 0, old_scheme_pos) != 0) {
        return false;
    }

    const std::size_t submitted_authority = scheme_pos + kSchemeMarker.size();
    const std::size_t old_authority = old_scheme_pos + kSchemeMarker.size();
    const std::size_t submitted_end =
        submitted.find_first_of("/?#", submitted_authority);
    const std::size_t old_end =
        old_value.find_first_of("/?#", old_authority);
    const std::size_t submitted_authority_end =
        submitted_end == std::string::npos ? submitted.size() : submitted_end;
    const std::size_t old_authority_end =
        old_end == std::string::npos ? old_value.size() : old_end;
    std::string submitted_path =
        submitted.substr(submitted_end == std::string::npos
                             ? submitted.size()
                             : submitted_end);
    const std::string old_path =
        old_value.substr(old_end == std::string::npos ? old_value.size()
                                                    : old_end);

    const std::size_t submitted_at = submitted.rfind(
        '@', submitted_authority_end);
    const std::size_t old_at = old_value.rfind(
        '@', old_authority_end);
    const bool has_submitted_userinfo =
        submitted_at != std::string::npos && submitted_at > submitted_authority;
    const bool has_old_userinfo =
        old_at != std::string::npos && old_at > old_authority;
    if (has_submitted_userinfo != has_old_userinfo) return false;

    std::string old_userinfo;
    std::string submitted_hostport;
    std::string old_hostport;
    if (has_submitted_userinfo) {
        submitted_hostport = submitted.substr(
            submitted_at + 1, submitted_authority_end - submitted_at - 1);
        old_hostport = old_value.substr(
            old_at + 1, old_authority_end - old_at - 1);
        old_userinfo =
            old_value.substr(old_authority, old_at - old_authority);
        if (old_userinfo.empty() ||
            old_userinfo.find("***") != std::string::npos) {
            return false;
        }
    } else {
        submitted_hostport = submitted.substr(
            submitted_authority, submitted_authority_end - submitted_authority);
        old_hostport = old_value.substr(
            old_authority, old_authority_end - old_authority);
    }
    if (submitted_hostport != old_hostport) return false;

    // Export also masks sensitive path segments and query values with "***".
    // Restore them positionally from the current local URL so same-machine
    // export -> import roundtrips while any unmasked difference still refuses.
    auto tail_parts = [](const std::string& s) {
        std::vector<std::string> parts;
        std::string cur;
        for (char c : s) {
            if (c == '/' || c == '?' || c == '&' || c == '#') {
                parts.push_back(cur);
                cur.clear();
                parts.push_back(std::string(1, c));
            } else {
                cur.push_back(c);
            }
        }
        parts.push_back(cur);
        return parts;
    };
    auto is_masked_part = [](const std::string& p) {
        return p == "***" || (p.size() > 4 && p.compare(p.size() - 4, 4, "=***") == 0);
    };
    const auto sub_parts = tail_parts(submitted_path);
    const auto old_parts = tail_parts(old_path);
    if (sub_parts.size() != old_parts.size()) return false;
    std::string merged_path;
    for (std::size_t i = 0; i < sub_parts.size(); ++i) {
        if (is_masked_part(sub_parts[i])) {
            if (is_masked_part(old_parts[i])) return false;
            merged_path += old_parts[i];
        } else if (sub_parts[i] == old_parts[i]) {
            merged_path += sub_parts[i];
        } else {
            return false;
        }
    }
    submitted_path = std::move(merged_path);

    restored = submitted.substr(0, submitted_authority) +
               (old_userinfo.empty() ? std::string() : old_userinfo + "@") +
               submitted_hostport + submitted_path;
    return true;
}

std::string url_endpoint_identity(const std::string& value) {
    static const std::string kSchemeMarker = "://";
    const auto scheme_pos = value.find(kSchemeMarker);
    if (scheme_pos == std::string::npos) return value;

    const auto authority_start = scheme_pos + kSchemeMarker.size();
    const auto end = value.find_first_of("/?#", authority_start);
    const auto authority_end =
        end == std::string::npos ? value.size() : end;
    const auto at = value.rfind('@', authority_end);
    const std::string hostport =
        at == std::string::npos
            ? value.substr(authority_start, authority_end - authority_start)
            : value.substr(at + 1, authority_end - at - 1);
    const std::string path =
        end == std::string::npos ? std::string() : value.substr(end);
    return value.substr(0, scheme_pos) + kSchemeMarker + hostport + path;
}

bool target_identity_mismatch(const Json& current, const Json& old) {
    if (!current.is_object() || !old.is_object()) return true;
    for (const char* key : {"type", "base_url"}) {
        if (!current.contains(key) || !old.contains(key) ||
            !current.at(key).is_string() || !old.at(key).is_string()) {
            continue;
        }
        const std::string submitted = current.at(key).get<std::string>();
        const std::string previous = old.at(key).get<std::string>();
        if (submitted.empty() || previous.empty()) continue;

        if (std::string(key) == "base_url" &&
            submitted.find("://") != std::string::npos &&
            previous.find("://") != std::string::npos) {
            if (url_endpoint_identity(submitted) ==
                url_endpoint_identity(previous)) {
                continue;
            }
        } else if (submitted == previous) {
            continue;
        }
        return true;
    }
    return false;
}

bool item_contains_masked_secret(const Json& item) {
    if (!item.is_object()) return false;
    for (const auto& [key, value] : item.items()) {
        if (!value.is_string()) continue;
        const std::string text = value.get<std::string>();
        if (text == "********" || text.find("***@") != std::string::npos) {
            return true;
        }
    }
    return false;
}

void restore_scalar(Json& current,
                    const Json& old,
                    const std::string& path,
                    std::vector<std::string>& missing) {
    if (!current.is_string()) return;
    const std::string value = current.get<std::string>();

    if (value == "********") {
        if (old.is_string()) {
            const std::string old_value = old.get<std::string>();
            if (!old_value.empty() && old_value != "********") {
                current = old_value;
                return;
            }
        }
        missing.push_back(path);
        return;
    }

    if (value.find("://") != std::string::npos && value.find("***") != std::string::npos) {
        if (old.is_string()) {
            std::string restored;
            if (masked_url_identity(value, old.get<std::string>(), restored)) {
                current = restored;
                return;
            }
        }
        missing.push_back(path +
                          (value.find("***@") != std::string::npos
                               ? " (userinfo)"
                               : " (masked-url-path/query)"));
    }
}

void restore_node(Json& current,
                  const Json& old,
                  const std::string& path,
                  std::vector<std::string>& missing);

void restore_array(Json& current,
                   const Json& old,
                   const std::string& path,
                   std::vector<std::string>& missing) {
    const bool transfer_targets =
        path == "web.transfer.targets" ||
        path == "config.web.transfer.targets";

    if (!old.is_array()) {
        // Unknown arrays have no stable pairing key.  Do not guess positional
        // credentials; leave sentinels for the caller to reject.
        for (std::size_t i = 0; i < current.size(); ++i) {
            const std::string item_path =
                path + "[" + std::to_string(i) + "]";
            if (current[i].is_object()) {
                Json empty = Json::object();
                restore_node(current[i], empty, item_path, missing);
            } else {
                Json empty;
                restore_scalar(current[i], empty, item_path, missing);
            }
        }
        return;
    }

    std::unordered_map<std::string, std::size_t> old_by_name;
    for (std::size_t i = 0; i < old.size(); ++i) {
        if (old[i].is_object() && old[i].contains("name") &&
            old[i]["name"].is_string()) {
            const std::string name = old[i]["name"].get<std::string>();
            if (!name.empty() && !old_by_name.count(name)) {
                old_by_name.emplace(name, i);
            }
        }
    }

    std::vector<bool> consumed(old.size(), false);
    std::vector<std::size_t> pending;

    for (std::size_t i = 0; i < current.size(); ++i) {
        const std::string item_path =
            path + "[" + std::to_string(i) + "]";
        std::size_t matched_index = old.size();
        if (current[i].is_object() && current[i].contains("name") &&
            current[i]["name"].is_string()) {
            const auto it = old_by_name.find(
                current[i]["name"].get<std::string>());
            if (it != old_by_name.end() && !consumed[it->second]) {
                matched_index = it->second;
            }
        }

        const bool has_mask =
            item_contains_masked_secret(current[i]);
        if (matched_index != old.size()) {
            consumed[matched_index] = true;
            if (current[i].is_object()) {
                restore_node(current[i], old[matched_index],
                             item_path, missing);
            } else {
                restore_scalar(current[i], old[matched_index],
                               item_path, missing);
            }
        } else if (transfer_targets && has_mask) {
            pending.push_back(i);
        } else {
            const std::string item_path =
                path + "[" + std::to_string(i) + "]";
            Json empty_item = Json::object();
            restore_node(current[i], empty_item, item_path, missing);
        }
    }

    if (!transfer_targets) return;

    std::vector<std::size_t> remaining_old;
    for (std::size_t i = 0; i < old.size(); ++i) {
        if (!consumed[i]) remaining_old.push_back(i);
    }
    if (pending.size() != remaining_old.size()) {
        for (std::size_t current_index : pending) {
            const std::string item_path =
                path + "[" + std::to_string(current_index) + "]";
            Json empty_item = Json::object();
            restore_node(current[current_index], empty_item,
                         item_path, missing);
        }
        return;
    }

    for (std::size_t i = 0; i < pending.size(); ++i) {
        const std::size_t current_index = pending[i];
        const std::size_t old_index = remaining_old[i];
        const std::string item_path =
            path + "[" + std::to_string(current_index) + "]";
        if (target_identity_mismatch(current[current_index],
                                     old[old_index])) {
            Json empty_item = Json::object();
            restore_node(current[current_index], empty_item,
                         item_path, missing);
            continue;
        }
        restore_node(current[current_index], old[old_index],
                     item_path, missing);
    }
}

void restore_node(Json& current,
                  const Json& old,
                  const std::string& path,
                  std::vector<std::string>& missing) {
    if (current.is_object()) {
        for (auto it = current.begin(); it != current.end(); ++it) {
            const std::string child_path =
                path.empty() ? it.key() : path + "." + it.key();
            const Json* old_child = nullptr;
            if (old.is_object() && old.contains(it.key())) {
                old_child = &old.at(it.key());
            }
            Json empty;
            const Json& old_value = old_child ? *old_child : empty;

            if (it->is_object()) {
                restore_node(*it, old_value, child_path, missing);
            } else if (it->is_array()) {
                restore_array(*it, old_value, child_path, missing);
            } else {
                restore_scalar(*it, old_value, child_path, missing);
            }
        }
    } else if (current.is_array()) {
        restore_array(current, old, path, missing);
    }
}

std::string read_text_file(const fs::path& path) {
    std::ifstream input(path, std::ios::binary);
    std::ostringstream buffer;
    buffer << input.rdbuf();
    if (!input) throw std::runtime_error("无法读取配置文件: " + path.string());
    return buffer.str();
}

void write_text_file(const fs::path& path, const std::string& contents) {
#if defined(_WIN32)
    const int fd = _open(path.string().c_str(),
                         _O_WRONLY | _O_CREAT | _O_TRUNC | _O_BINARY,
                         _S_IREAD | _S_IWRITE);
    if (fd < 0) throw std::runtime_error("无法写入临时文件: " + path.string());
    const auto written = _write(fd, contents.data(),
                                static_cast<unsigned int>(contents.size()));
    const int commit_rc = _commit(fd);
    _close(fd);
    if (written < 0 || static_cast<std::size_t>(written) != contents.size() ||
        commit_rc != 0) {
        throw std::runtime_error("写入或刷新配置临时文件失败: " +
                                 path.string());
    }
#else
    const int fd = ::open(path.c_str(),
                          O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (fd < 0) throw std::runtime_error("无法写入临时文件: " + path.string());
    const ssize_t written =
        ::write(fd, contents.data(), contents.size());
    const int sync_rc = fsync(fd);
    ::close(fd);
    if (written < 0 || static_cast<std::size_t>(written) != contents.size() ||
        sync_rc != 0) {
        throw std::runtime_error("写入或刷新配置临时文件失败: " +
                                 path.string());
    }
#endif
}

}  // namespace

Json merge_config_documents(const Json& base, const Json& overlay) {
    if (overlay.is_null()) return Json();
    if (!base.is_object() || !overlay.is_object()) return overlay;

    Json result = base;
    for (auto it = overlay.begin(); it != overlay.end(); ++it) {
        if (it->is_null()) {
            result.erase(it.key());
        } else if (it->is_object() && result.contains(it.key()) &&
                   result.at(it.key()).is_object()) {
            result[it.key()] =
                merge_config_documents(result.at(it.key()), *it);
        } else {
            result[it.key()] = *it;
        }
    }
    return result;
}

MaskRestoreResult restore_masked_values(Json& tree, const Json& old_tree) {
    MaskRestoreResult result;
    restore_node(tree, old_tree, {}, result.missing);
    result.ok = result.missing.empty();
    return result;
}

std::string config_backup_path(const std::string& config_path,
                               const std::string& data_dir) {
    fs::path config(config_path);
    fs::path dir = data_dir.empty() ? config.parent_path() : fs::path(data_dir);
    if (dir.empty()) dir = ".";
    return (dir / (config.filename().string() + ".bak")).string();
}

void atomic_write_file(const fs::path& path, const std::string& contents,
                       std::error_code* error) {
    if (path.empty()) throw std::invalid_argument("配置路径不能为空");
    fs::path parent = path.parent_path();
    if (parent.empty()) parent = ".";
    fs::create_directories(parent);

    const unsigned long long counter =
        g_temp_counter.fetch_add(1, std::memory_order_relaxed) + 1;
    const auto pid =
#if defined(_WIN32)
        static_cast<unsigned long long>(_getpid());
#else
        static_cast<unsigned long long>(::getpid());
#endif
    ;
    fs::path temp = parent /
                    ("." + path.filename().string() + "." +
                     std::to_string(pid) + "." + std::to_string(counter) +
                     ".tmp");

    try {
        write_text_file(temp, contents);
        std::error_code permissions_error;
        fs::permissions(temp,
                        fs::perms::owner_read | fs::perms::owner_write,
                        permissions_error);

        std::error_code rename_error;
        for (int attempt = 0; attempt < 5; ++attempt) {
            rename_error.clear();
            fs::rename(temp, path, rename_error);
            if (!rename_error) {
                if (error) error->clear();
                return;
            }
            if (rename_error.value() != static_cast<int>(std::errc::permission_denied)) {
                break;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }

        std::error_code remove_error;
        fs::remove(temp, remove_error);
        if (error) *error = rename_error;
        throw std::runtime_error("原子替换配置文件失败: " +
                                 rename_error.message());
    } catch (...) {
        std::error_code remove_error;
        fs::remove(temp, remove_error);
        throw;
    }
}

ConfigWriteResult write_config_document(const std::string& config_path,
                                       const std::string& data_dir,
                                       const Json& tree) {
    std::lock_guard<std::mutex> lock(g_write_mutex);
    ConfigWriteResult result;
    result.config_path = config_path;
    result.written = tree;

    if (config_path.empty()) {
        result.ok = false;
        result.error_code = "config_path_missing";
        result.error = "未配置固定配置文件路径，不能持久化";
        result.http_status = 500;
        return result;
    }

    fs::path path(config_path);
    fs::path backup_path(config_backup_path(config_path, data_dir));
    result.backup_path = backup_path;

    try {
        fs::create_directories(path.parent_path().empty() ? "."
                                                         : path.parent_path());
        fs::create_directories(backup_path.parent_path().empty()
                                   ? "."
                                   : backup_path.parent_path());

        // Validate the exact serialized bytes through the same startup path.
        const std::string yaml_text = tree.dump(2, ' ', false);
        fs::path validate_path =
            path.parent_path() /
            ("." + path.filename().string() + ".validate.tmp");
        try {
            write_text_file(validate_path, yaml_text);
            ConfigLoadResult validation =
                load_config_file(validate_path.string());
            std::error_code remove_error;
            fs::remove(validate_path, remove_error);
            if (!validation.config || !validation.errors.empty()) {
                result.ok = false;
                result.error_code = "config_validation_failed";
                result.http_status = 400;
                result.error = validation.errors.empty()
                                   ? "配置校验失败"
                                   : validation.errors.front();
                result.reloaded = std::move(validation);
                return result;
            }
        } catch (...) {
            std::error_code remove_error;
            fs::remove(validate_path, remove_error);
            throw;
        }

        const bool existed = fs::exists(path);
        if (existed) {
            const std::string old_bytes = read_text_file(path);
            atomic_write_file(backup_path, old_bytes);
            result.backup_created = true;
        }

        atomic_write_file(path, yaml_text);
        result.temp_path.clear();

        ConfigLoadResult reloaded = load_config_file(path.string());
        if (!reloaded.config || !reloaded.errors.empty()) {
            result.ok = false;
            result.error_code = "config_reload_failed";
            result.http_status = 400;
            result.error = reloaded.errors.empty()
                               ? "写盘后重新解析配置失败"
                               : reloaded.errors.front();
            result.reloaded = std::move(reloaded);

            std::error_code restore_error;
            if (existed && fs::exists(backup_path)) {
                const std::string backup_bytes = read_text_file(backup_path);
                atomic_write_file(path, backup_bytes);
            } else {
                fs::remove(path, restore_error);
            }
            return result;
        }

        result.reloaded = std::move(reloaded);
        return result;
    } catch (const std::exception& error) {
        result.ok = false;
        result.error_code = "config_write_failed";
        result.http_status = 500;
        result.error = error.what();
        return result;
    }
}

}  // namespace auto_qb::config_runtime
