#pragma once

#include <nlohmann/json.hpp>

#include <stdexcept>
#include <string>

namespace auto_qb::platform {

using Json = nlohmann::ordered_json;

class YamlError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

Json parse_yaml_string(const std::string& text);
Json parse_yaml_file(const std::string& path);

}  // namespace auto_qb::platform