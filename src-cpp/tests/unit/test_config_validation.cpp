#include "test_framework.hpp"

#include <filesystem>
#include <fstream>
#include <string>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/platform/fs.hpp"

int main(int argc, char** argv) {
    if (argc < 2) {
        std::cerr << "usage: test_config_validation <fixture.json>\n";
        return 2;
    }
    using auto_qb::platform::Json;
    const auto text = auto_qb::platform::read_text_file(argv[1]);
    const auto cases = Json::parse(text);
    CHECK(cases.is_array());
    for (const auto& item : cases) {
        const auto& name = item.at("name").get<std::string>();
        const auto actual = auto_qb::config_runtime::validate_config(item.at("input"));
        const auto expected = item.at("errors").get<std::vector<std::string>>();
        if (actual != expected) {
            std::cerr << "[CASE FAIL] " << name << "\n";
            for (const auto& e : actual) std::cerr << "  actual:   " << e << "\n";
            for (const auto& e : expected) std::cerr << "  expected: " << e << "\n";
            ++auto_qb::test::failures();
        }
    }

    auto validate_text = [](const std::string& text) {
        return auto_qb::config_runtime::validate_config(Json::parse(text));
    };
    auto has_error = [](const std::vector<std::string>& errors, const std::string& needle) {
        for (const auto& e : errors) {
            if (e.find(needle) != std::string::npos) return true;
        }
        return false;
    };

    // Boundary matrix: main_tick / intervals / state_save_interval 0 and exact error classes.
    CHECK(validate_text(R"({"config":{"main_tick":"0.5S","sync_interval":"1S","state_save_interval":0}})").empty());
    CHECK(!validate_text(R"({"config":{"main_tick":"0.4S"}})").empty());
    CHECK(!validate_text(R"({"config":{"sync_interval":"0S"}})").empty());
    CHECK(!validate_text(R"({"config":{"state_save_interval":"5S"}})").empty());
    CHECK(!validate_text(R"({"config":{"state_save_interval":0.5}})").empty());
    CHECK(!validate_text(R"({"config":{"max_tasks_per_tick":0}})").empty());
    CHECK(validate_text(R"({"config":{"data_dir":"/tmp/x","state_save_interval":0}})").empty());
    CHECK(validate_text(R"({"config":{"hr":{"exclude_tags":[]}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"hr":{"exclude_tags":["regex:["]}}})"), "非法正则"));
    // gslc minimal structural validation: invalid period, non-increasing threshold, bad direction key.
    CHECK(has_error(validate_text(R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"week","upload_curve":[{"1KiB":{"upload_speed_limit":"1MiB/s"}}]}}]}}})"), "period"));
    CHECK(has_error(validate_text(R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"day","upload_curve":[{"2KiB":{"upload_speed_limit":"1MiB/s"}},{"1KiB":{"upload_speed_limit":"1MiB/s"}}]}}]}}})"), "严格递增"));
    CHECK(has_error(validate_text(R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"day","upload_curve":[{"1KiB":{"download_speed_limit":"1MiB/s"}}]}}]}}})"), "upload_speed_limit"));
    CHECK(validate_text(R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"7D","upload_curve":[{"1KiB":{"upload_speed_limit":"1MiB/s"}}],"download_curve":[{"2KiB":{"download_speed_limit":"1MiB/s"}}]}}]}}})").empty());

    // C++ security extension: explicit https scheme in qbittorrent.host.
    CHECK(validate_text(R"({"config":{"qbittorrent":{"host":"https://qb.example.com"}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"qbittorrent":{"host":"ftp://qb.example.com"}}})"), "scheme"));

    // Invalid scheme error must redact host userinfo (no password leak in diagnostics).
    const auto userinfo_errors =
        validate_text(R"({"config":{"qbittorrent":{"host":"ftp://user:secret@qb.example.com:21"}}})");
    CHECK(has_error(userinfo_errors, "ftp://qb.example.com:21"));
    for (const auto& e : userinfo_errors) CHECK(e.find("secret") == std::string::npos);

    // strip_none keeps empty tri_state HR fields on site entries, strips everywhere else.
    const Json tri_raw = Json::parse(R"({
      "config": {
        "hr": {"add_tag": ""},
        "trackers": {
          "site1": {"hr": {"add_tag": "", "add_category": "", "exclude_tags": "", "add_tag_for_satisfied": "x"}},
          "site2": {"hr": {"add_category_for_satisfied": "", "add_tag": null}}
        }
      }
    })");
    const Json tri = auto_qb::config_runtime::strip_none(tri_raw);
    CHECK(!tri.at("config").at("hr").contains("add_tag"));
    const auto& site1_hr = tri.at("config").at("trackers").at("site1").at("hr");
    CHECK(site1_hr.contains("add_tag") && site1_hr.at("add_tag").get<std::string>().empty());
    CHECK(site1_hr.contains("add_category") && site1_hr.at("add_category").get<std::string>().empty());
    CHECK(!site1_hr.contains("exclude_tags"));
    const auto& site2_hr = tri.at("config").at("trackers").at("site2").at("hr");
    CHECK(site2_hr.contains("add_category_for_satisfied"));
    CHECK(!site2_hr.contains("add_tag"));  // null is still stripped even on tri_state keys

    // Normalization turns flat YAML rule conditions/actions into the normalized tree/shape.
    Json raw = Json::parse(R"({
      "config": {
        "r_rules": {"r": {"trigger": "interval", "conditions": [{"size": ">=1KiB"}], "actions": [{"add_tags": ["x"]}]}}
      }
    })");
    auto normalized = auto_qb::config_runtime::normalize_rules_config(raw);
    CHECK(normalized.at("config").at("r_rules").at("r").at("conditions").is_object());
    CHECK(normalized.at("config").at("r_rules").at("r").at("actions").at(0).at("type") == "add_tags");
    CHECK(auto_qb::config_runtime::validate_config(normalized).empty());

    // load_config_file: missing file, malformed YAML, blank segments stripping, HTTPS base_url.
    const auto base = std::filesystem::temp_directory_path() / "auto_qb_test_config";
    std::error_code ec;
    std::filesystem::remove_all(base, ec);
    std::filesystem::create_directories(base);
    auto missing = auto_qb::config_runtime::load_config_file((base / "missing.yml").string());
    CHECK(missing.config == nullptr);
    CHECK(!missing.errors.empty());

    const auto bad_yaml = base / "bad.yml";
    {
        std::ofstream out(bad_yaml, std::ios::binary);
        out << "config: [unterminated\n";
    }
    auto bad = auto_qb::config_runtime::load_config_file(bad_yaml.string());
    CHECK(bad.config == nullptr);
    CHECK(!bad.errors.empty());

    const auto blanks = base / "blanks.yml";
    {
        std::ofstream out(blanks, std::ios::binary);
        out << "config:\n"
            << "  hr:\n"
            << "  qb_traffic:\n"
            << "  notify:\n"
            << "  state_file: \"\"\n"
            << "  qbittorrent:\n"
            << "    host: https://qb.example.com\n"
            << "    port: 443\n"
            << "    username: u\n"
            << "    password: \"\"\n";
    }
    auto blank_loaded = auto_qb::config_runtime::load_config_file(blanks.string());
    CHECK(blank_loaded.config != nullptr);
    if (blank_loaded.config) {
        CHECK_EQ(blank_loaded.config->qb->base_url, std::string("https://qb.example.com:443"));
        CHECK(blank_loaded.config->runtime->state_file.find("state.json") != std::string::npos);
    }

    const auto bad_cfg = base / "bad_cfg.yml";
    {
        std::ofstream out(bad_cfg, std::ios::binary);
        out << "config:\n  main_tick: 0.4S\n  max_tasks_per_tick: 0\n";
    }
    auto invalid = auto_qb::config_runtime::load_config_file(bad_cfg.string());
    CHECK(invalid.config == nullptr);
    CHECK(invalid.errors.size() >= 2);

    // add_episode_tags: YAML scalars arrive as JSON strings, so enabled: true must parse via parse_bool.
    const auto episode_valid = base / "episode.yml";
    {
        std::ofstream out(episode_valid, std::ios::binary);
        out << "config:\n"
            << "  add_episode_tags:\n"
            << "    enabled: true\n"
            << "    add_tag_single: \"EP-${episode_first}\"\n"
            << "    add_tag_multi: \"EP-${episode_first}-${episode_last}\"\n";
    }
    auto episode_loaded = auto_qb::config_runtime::load_config_file(episode_valid.string());
    CHECK(episode_loaded.config != nullptr);
    if (episode_loaded.config) {
        CHECK(episode_loaded.config->add_episode_tags.enabled);
        CHECK_EQ(episode_loaded.config->add_episode_tags.add_tag_single, std::string("EP-${episode_first}"));
        CHECK_EQ(episode_loaded.config->add_episode_tags.add_tag_multi,
                 std::string("EP-${episode_first}-${episode_last}"));
    }

    const auto episode_defaults = base / "episode_defaults.yml";
    {
        std::ofstream out(episode_defaults, std::ios::binary);
        out << "config:\n"
            << "  add_episode_tags: {}\n";
    }
    auto episode_default_loaded = auto_qb::config_runtime::load_config_file(episode_defaults.string());
    CHECK(episode_default_loaded.config != nullptr);
    if (episode_default_loaded.config) {
        CHECK(!episode_default_loaded.config->add_episode_tags.enabled);
        CHECK_EQ(episode_default_loaded.config->add_episode_tags.add_tag_single, std::string("zE${episode_first}"));
        CHECK_EQ(episode_default_loaded.config->add_episode_tags.add_tag_multi,
                 std::string("zE${episode_first}-${episode_last}"));
    }

    const auto episode_false = base / "episode_false.yml";
    {
        std::ofstream out(episode_false, std::ios::binary);
        out << "config:\n"
            << "  add_episode_tags:\n"
            << "    enabled: \"false\"\n";
    }
    auto episode_false_loaded = auto_qb::config_runtime::load_config_file(episode_false.string());
    CHECK(episode_false_loaded.config != nullptr);
    if (episode_false_loaded.config) CHECK(!episode_false_loaded.config->add_episode_tags.enabled);

    const auto episode_bad_bool = base / "episode_bad_bool.yml";
    {
        std::ofstream out(episode_bad_bool, std::ios::binary);
        out << "config:\n"
            << "  add_episode_tags:\n"
            << "    enabled: maybe\n";
    }
    auto episode_bad_bool_loaded = auto_qb::config_runtime::load_config_file(episode_bad_bool.string());
    CHECK(episode_bad_bool_loaded.config == nullptr);
    CHECK(has_error(episode_bad_bool_loaded.errors, "config.add_episode_tags.enabled"));

    const auto episode_empty_template = base / "episode_empty_template.yml";
    {
        std::ofstream out(episode_empty_template, std::ios::binary);
        out << "config:\n"
            << "  add_episode_tags:\n"
            << "    add_tag_single: \"\"\n";
    }
    // Raw validate rejects empty template; load strips empty strings (strip_none), so the default remains.
    CHECK(has_error(validate_text(R"({"config":{"add_episode_tags":{"add_tag_single":""}}})"),
                    "config.add_episode_tags.add_tag_single"));
    auto episode_empty_loaded = auto_qb::config_runtime::load_config_file(episode_empty_template.string());
    CHECK(episode_empty_loaded.config != nullptr);
    if (episode_empty_loaded.config) {
        CHECK_EQ(episode_empty_loaded.config->add_episode_tags.add_tag_single, std::string("zE${episode_first}"));
    }

    const auto episode_bad_type = base / "episode_bad_type.yml";
    {
        std::ofstream out(episode_bad_type, std::ios::binary);
        out << "config:\n"
            << "  add_episode_tags: []\n";
    }
    auto episode_bad_type_loaded = auto_qb::config_runtime::load_config_file(episode_bad_type.string());
    CHECK(episode_bad_type_loaded.config == nullptr);
    CHECK(has_error(episode_bad_type_loaded.errors, "config.add_episode_tags"));

    // F13: add_tag_single/add_tag_multi non-string (number/array/object) and whitespace-only paths
    // must all report exact error path and "必须是非空字符串".
    struct BadTemplateCase {
        const char* json;
        const char* where;
    };
    const BadTemplateCase bad_templates[] = {
        {R"({"config":{"add_episode_tags":{"add_tag_single":123}}})", "config.add_episode_tags.add_tag_single"},
        {R"({"config":{"add_episode_tags":{"add_tag_multi":456}}})", "config.add_episode_tags.add_tag_multi"},
        {R"({"config":{"add_episode_tags":{"add_tag_single":["x"]}}})", "config.add_episode_tags.add_tag_single"},
        {R"({"config":{"add_episode_tags":{"add_tag_multi":["x"]}}})", "config.add_episode_tags.add_tag_multi"},
        {R"({"config":{"add_episode_tags":{"add_tag_single":{"x":1}}}})", "config.add_episode_tags.add_tag_single"},
        {R"({"config":{"add_episode_tags":{"add_tag_multi":{"x":1}}}})", "config.add_episode_tags.add_tag_multi"},
        {R"({"config":{"add_episode_tags":{"add_tag_single":"  \t "}}})", "config.add_episode_tags.add_tag_single"},
        {R"({"config":{"add_episode_tags":{"add_tag_multi":"   "}}})", "config.add_episode_tags.add_tag_multi"},
    };
    for (const auto& c : bad_templates) {
        const auto errors = validate_text(c.json);
        CHECK_EQ(errors.size(), static_cast<std::size_t>(1));
        if (!errors.empty()) {
            CHECK_EQ(errors[0], std::string(c.where) + ": 必须是非空字符串");
        }
    }

    std::filesystem::remove_all(base, ec);
    return auto_qb::test::finish("config_validation");
}