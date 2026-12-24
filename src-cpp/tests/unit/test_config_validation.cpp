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
    std::filesystem::remove_all(base, ec);
    return auto_qb::test::finish("config_validation");
}