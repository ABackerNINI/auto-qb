#include "auto_qb/platform/yaml.hpp"

#include <ryml/ryml.hpp>
#include <ryml/ryml_std.hpp>

#include <fstream>
#include <sstream>
#include <string_view>

namespace auto_qb::platform {

namespace {

void yaml_parse_error(c4::csubstr msg, c4::yml::ErrorDataParse const&, void*) {
    throw YamlError(std::string(msg.str, msg.len));
}

void yaml_basic_error(c4::csubstr msg, c4::yml::ErrorDataBasic const&, void*) {
    throw YamlError(std::string(msg.str, msg.len));
}

Json node_to_json(ryml::ConstNodeRef node) {
    if (node.invalid()) return Json();
    if (node.is_map()) {
        Json out = Json::object();
        for (auto child : node.children()) {
            const auto key = child.has_key() ? std::string(child.key().data(), child.key().size()) : std::string();
            out[key] = node_to_json(child);
        }
        return out;
    }
    if (node.is_seq()) {
        Json out = Json::array();
        for (auto child : node.children()) out.push_back(node_to_json(child));
        return out;
    }
    // Unquoted YAML null/empty values are Python None, not the string "null"
    // or "".  val_is_null() excludes quoted scalars.
    if (node.has_val() && node.val_is_null()) return Json(nullptr);
    const auto value = node.has_val() ? std::string(node.val().data(), node.val().size()) : std::string();
    return Json(value);
}

}  // namespace

Json parse_yaml_string(const std::string& text) {
    if (text.find_first_not_of(" \t\r\n") == std::string::npos) return Json();
    ryml::Callbacks callbacks;
    callbacks.set_error_parse(yaml_parse_error);
    callbacks.set_error_basic(yaml_basic_error);
    ryml::EventHandlerTree handler(callbacks);
    ryml::Parser parser(&handler);
    ryml::Tree tree = ryml::parse_in_arena(&parser, ryml::to_csubstr(text));
    if (tree.rootref().invalid()) return Json();
    return node_to_json(tree.rootref());
}

Json parse_yaml_file(const std::string& path) {
    std::ifstream input(path, std::ios::binary);
    if (!input) throw YamlError("无法打开配置文件: " + path);
    std::ostringstream buffer;
    buffer << input.rdbuf();
    try {
        return parse_yaml_string(buffer.str());
    } catch (const std::exception& e) {
        throw YamlError(std::string("YAML 解析失败: ") + e.what());
    }
}

}  // namespace auto_qb::platform