#pragma once

#include <filesystem>
#include <string>

namespace auto_qb::platform {

std::string read_text_file(const std::filesystem::path& path);
bool file_exists(const std::filesystem::path& path);
void ensure_parent_directory(const std::filesystem::path& path);
void atomic_write_file(const std::filesystem::path& path, const std::string& content);
void ensure_directory(const std::filesystem::path& path);

}  // namespace auto_qb::platform