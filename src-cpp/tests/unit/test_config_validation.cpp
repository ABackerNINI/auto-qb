#include "test_framework.hpp"

#include <cstdio>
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

    // 站点 hr 段校验: 基线合法; 缺必填时长/非法 condition/非法 ratio 聚合报错。
    CHECK(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D"}}}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{}}}}})"),
                    "required_seeding_time"));
    CHECK(has_error(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D","condition":"99XB"}}}}})"),
                    "condition"));
    CHECK(has_error(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D","required_share_ratio":"abc"}}}}})"),
                    "required_share_ratio"));

    // condition 边界: 空串回落默认 dlratio/0.8 合法; 0%/200%/-5%/0MiB 拒绝。
    CHECK(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D","condition":""}}}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D","condition":"0%"}}}}})"), "condition"));
    CHECK(has_error(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D","condition":"200%"}}}}})"), "condition"));
    CHECK(has_error(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D","condition":"-5%"}}}}})"), "condition"));
    CHECK(has_error(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D","condition":"0MiB"}}}}})"), "condition"));

    // required_share_ratio 越界: 101 / -1 命中 [0,100] 范围报错。
    CHECK(has_error(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D","required_share_ratio":"101"}}}}})"), "required_share_ratio"));
    CHECK(has_error(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D","required_share_ratio":"-1"}}}}})"), "required_share_ratio"));

    // tracker hr 排除表非法正则 / 额外做种时间非法格式。
    CHECK(has_error(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D","exclude_tags":["regex:["]}}}}})"), "非法正则"));
    CHECK(has_error(validate_text(R"({"config":{"trackers":{"t":{"domains":["a.example"],"hr":{"required_seeding_time":"3D","extra_seeding_time":"bogus"}}}}})"), "无效时间格式"));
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

    // F12: whitespace-only state_file is an explicit invalid path, not an
    // unset value.  Exact "" and null are removed by strip_none before the
    // validator; spaces, tabs and line breaks must reach validation and fail.
    for (const char* whitespace : {" ", "\t", "\n", " \t\n "}) {
        Json whitespace_state;
        whitespace_state["config"]["state_file"] = whitespace;
        const auto errors =
            auto_qb::config_runtime::validate_config(whitespace_state);
        CHECK(has_error(errors, "config.state_file: 不能为空"));

        // Exact ""/null are the only unset forms stripped here; whitespace is
        // preserved so validation can report it as an invalid explicit path.
        const Json stripped =
            auto_qb::config_runtime::strip_none(whitespace_state);
        CHECK(stripped.at("config").contains("state_file"));
        CHECK_EQ(stripped.at("config").at("state_file").get<std::string>(),
                 std::string(whitespace));
    }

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
    const auto_qb::test::ScopedTempDir base("auto_qb_test_config");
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

    // Rules engine slice: nested condition tree/action validation and execute_once/evaluation enums.
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"trigger":"on_torrent_field_changed","conditions":{"all":[{"size":">=1KiB"},{"any":[{"tags":["a","b"]},{"not":{"path":["regex:tmp"]}}]}]},"actions":[{"type":"add_tags","params":{"tags":["x"]},"on_error":{"policy":"retry","retries":2,"backoff":"5S"}},{"checking":{"basic_check":"filelist"},"on_error":{"policy":"continue"}}],"execute_once":"per_state","evaluation":"first_match","watch_fields":["tags"]}}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"all":[{"bogus":"x"}]}}}}})"), "未知条件"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"not":{"size":["x"]}}}}}})"), "必须是字符串"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"type":"add_tags","tags":["x"],"on_error":{"policy":"explode"}}]}}}})"), "policy 取值非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"type":"teleport"}]}}}})"), "未知动作"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"execute_once":"yearly"}}}})"), "execute_once 取值非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"evaluation":"some"}}}})"), "evaluation"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"watch_fields":"tags"}}}})"), "watch_fields"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"evaluation":"any"}}}})"), "evaluation"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"trigger":"on_torrent_added","watch_fields":["tags"]}}}})"), "watch_fields 仅在"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"trigger":"on_torrent_field_changed","watch_fields":["bogus"]}}}})"), "取值限"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"size":{"a":1}}}}}})"), "必须是字符串"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"all":[{"size":">="}]}}}}})"), "表达式或单位非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"size":"> 10XB"}}}}})"), "表达式或单位非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"seedtime":"> 5Q"}}}}})"), "表达式或单位非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"upload_ratio":">=abc"}}}}})"), "表达式或单位非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"state":["is_downloading&"]}}}}})"), "非法状态属性或空状态段"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"state":["is_foo"]}}}}})"), "非法状态属性或空状态段"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"state":["is_downloading&is_uploading"]}}}}})"), "") == false);
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"date_time":{"day_of_month":"1-40"}}}}}})"), "区间非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"date_time":{"day_of_week":"0-7"}}}}}})"), "区间非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"date_time":{"time":"25:00"}}}}}})"), "时段串非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"date_time":{"time":"23:00-24:00"}}}}}})"), "时段串非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"date_time":{"time":"23:60"}}}}}})"), "时段串非法"));
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"date_time":{"time":"23:59"}}}}}})").empty());
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"date_time":{"time":"00:00"}}}}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"freespace":{"path":"/tmp"}}}}}})"), "amount"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"freespace":{"path":"","amount":">=1GiB"}}}}}})"), "path"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"freespace":{"path":"/tmp","amount":"oops"}}}}}})"), "表达式或单位非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"hr":"bogus"}}}}})"), "hr 条件 mode 非法"));
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"hr":"condition-not-met"}}}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"tags":["regex:["]}}}}})"), "非法正则"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"category":["regex:("]}}}}})"), "非法正则"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"trackers":["regex:*"]}}}}})"), "非法正则"));
    // Python re 常见写法兼容；C++ 引擎确实不支持的语法给出明确不兼容提示。
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"tags":["regex:(?i)abc"]}}}}})").empty());
    CHECK(validate_text(R"J({"config":{"r_rules":{"r":{"conditions":{"tags":["regex:(?P<w>ab)-(?P=w)"]}}}}})J").empty());
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"tags":["regex:\\Aabc\\Z"]}}}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"tags":["regex:(?<=a)b"]}}}}})"),
                    "Python re 不兼容"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"expr":"   "}}}}})"), "expr"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"expr":"tor.saved > 1"}}}}})"),
                    "未知取值 'tor.saved'"));
    CHECK(validate_text(R"JSON({"config":{"r_rules":{"r":{"conditions":{"expr":"(tor.ratio > 1.0) and (tor.size >= 1GiB)"}}}}})JSON")
              .empty());
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"expr":"tor.ratio + 1.0"}}}}})"),
                    "结果必须是布尔"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"expr":"sys.upload_today > 1GiB"}}}}})"),
                    "名字不可用"));
    // 数据源门控放行三态（对齐 Python config/validation/rules.py::_expr_gate）与嵌套传递
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"expr":"sys.upload_today > 1GiB"}}},"traffic_source":{"provider":"traffic_monitor","traffic_monitor":{"dat_path":"/tmp/dat"}}}})").empty());
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"expr":"sys.upload_today > 1GiB"}}},"traffic_source":{"enabled":false}}})").empty());
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"expr":"sys.upload_today > 1GiB"}}},"traffic_source":{"provider":"global_traffic_monitor"}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"all":[{"not":{"expr":"sys.upload_today > 1GiB"}}]}}}}})"),
                    "名字不可用"));
    // 嵌套传递正向: 门控已配置时 all/not 嵌套内的 gated 名应放行(递归不得重置门控状态)
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"all":[{"not":{"expr":"sys.upload_today > 1GiB"}}]}}},"traffic_source":{"provider":"traffic_monitor","traffic_monitor":{"dat_path":"/tmp/dat"}}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"conditions":{"size":">=1KiB","tags":["a"]}}}}})"), "单键"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"remove_tags":["regex:["]}]}}}})"), "非法正则"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"checking":true}]}}}})"), "只接受 dict"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"checking":{"basic_check":"filelist","bogus":1}}]}}}})"), "未知键"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"checking":{}}]}}}})"), "必须配置 basic_check"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"checking":{"basic_check":"wat"}}]}}}})"), "basic_check 取值非法"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"checking":{"basic_check":"custom"}}]}}}})"), "custom_basic_check_program_path"));
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"checking":{"basic_check":"custom","custom_basic_check_program_path":"/bin/check"}}]}}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"checking":{"basic_check":"filelist","custom_basic_check_timeout":"oops"}}]}}}})"), "无效时间格式"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"checking":{"basic_check":"filelist","recheck_fail_cooldown":"0S"}}]}}}})"), "必须为正时间"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"checking":{"basic_check":"filelist","without_reference":{"enabled":true,"mode":"bogus"}}}]}}}})"), "取值非法"));
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"checking":{"basic_check":"filelist","with_reference":{"enabled":true,"mode":"full-checking","auto_start":false}}}]}}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"type":"add_tags","params":{"tags":["x"]},"on_error":{"policy":"retry","bogus":1}}]}}}})"), "未知键"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"type":"add_tags","params":{"tags":["x"]},"on_error":{"policy":"retry","retries":"abc"}}]}}}})"), "retries 必须是整数"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"type":"add_tags","params":{"tags":["x"]},"on_error":{"policy":"retry","retries":-1}}]}}}})"), "retries 必须 >= 0"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"type":"add_tags","params":{"tags":["x"]},"on_error":{"policy":"retry","backoff":"abc"}}]}}}})"), "backoff 必须是数字"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"type":"add_tags","params":{"tags":["x"]},"on_error":{"policy":"retry","backoff":-1}}]}}}})"), "backoff 必须 > 0"));
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"type":"add_tags","params":{"tags":["x"]},"on_error":{"policy":"retry","backoff":0}}]}}}})"), "backoff 必须 > 0"));
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"actions":[{"type":"add_tags","params":{"tags":["x"]},"on_error":{"policy":"retry","retries":0,"backoff":1.5}}]}}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"r_rules":{"r":{"trigger":"on_torrent_deleted","actions":[{"add_tags":["x"]}]}}}})"), "不适用于 trigger"));
    CHECK(validate_text(R"({"config":{"r_rules":{"r":{"trigger":"on_torrent_deleted","actions":[{"print_torrent_details":{}}]}}}})").empty());

    // F12/F13: YAML load preserves nested date_time/freespace fields, bool/number strings,
    // size mirror, legacy/type action params and on_error parsing.
    const auto rules_yaml = base / "rules_load.yml";
    {
        std::ofstream out(rules_yaml, std::ios::binary);
        out << "config:\n"
            << "  my_rules:\n"
            << "    r_nested:\n"
            << "      trigger: on_torrent_added\n"
            << "      evaluation: all\n"
            << "      conditions:\n"
            << "        all:\n"
            << "          - date_time:\n"
            << "              day_of_month: \"1-31\"\n"
            << "              day_of_week: \"1-7\"\n"
            << "              time: \"23:00-01:00\"\n"
            << "              enabled: false\n"
            << "          - freespace:\n"
            << "              path: /tmp\n"
            << "              amount: \">=1GiB\"\n"
            << "              nested:\n"
            << "                arr: [a, b]\n"
            << "                obj:\n"
            << "                  num: 12\n"
            << "          - size: \">=1KiB\"\n"
            << "      actions:\n"
            << "        - type: add_category\n"
            << "          params:\n"
            << "            format: \"动画/{category}\"\n"
            << "            overwrite: false\n"
            << "        - checking:\n"
            << "            basic_check: filelist\n"
            << "            with_reference:\n"
            << "              enabled: true\n"
            << "              mode: full-checking\n"
            << "        - type: add_tags\n"
            << "          params:\n"
            << "            tags: [x]\n"
            << "          on_error:\n"
            << "            policy: retry\n"
            << "            retries: 2\n"
            << "            backoff: 5S\n";
    }
    auto rules_loaded = auto_qb::config_runtime::load_config_file(rules_yaml.string());
    if (!rules_loaded.errors.empty()) {
        for (const auto& err : rules_loaded.errors) std::fprintf(stderr, "rules load error: %s\n", err.c_str());
    }
    CHECK_EQ(rules_loaded.errors.size(), static_cast<std::size_t>(0));
    CHECK(rules_loaded.config != nullptr);
    if (rules_loaded.config) {
        const auto& rules = rules_loaded.config->rules;
        CHECK_EQ(rules.size(), static_cast<std::size_t>(1));
        if (!rules.empty()) {
            const auto& rule = rules[0];
            CHECK_EQ(rule.group, std::string("my_rules"));
            CHECK_EQ(rule.name, std::string("r_nested"));
            CHECK_EQ(rule.size_condition, std::string(">=1KiB"));
            CHECK_EQ(rule.conditions.kind, std::string("all"));
            CHECK_EQ(rule.conditions.children.size(), static_cast<std::size_t>(3));
            if (rule.conditions.children.size() >= 3) {
                const auto& dt = rule.conditions.children[0];
                CHECK_EQ(dt.kind, std::string("date_time"));
                CHECK_EQ(dt.fields.at("day_of_month"), std::string("1-31"));
                CHECK_EQ(dt.fields.at("day_of_week"), std::string("1-7"));
                CHECK_EQ(dt.fields.at("time"), std::string("23:00-01:00"));
                CHECK_EQ(dt.fields.at("enabled"), std::string("false"));
                const auto& fs = rule.conditions.children[1];
                CHECK_EQ(fs.kind, std::string("freespace"));
                CHECK_EQ(fs.fields.at("path"), std::string("/tmp"));
                CHECK_EQ(fs.fields.at("amount"), std::string(">=1GiB"));
                CHECK_EQ(fs.fields.at("nested.arr"), std::string("a,b"));
                CHECK_EQ(fs.fields.at("nested.obj.num"), std::string("12"));
            }
            CHECK_EQ(rule.actions.size(), static_cast<std::size_t>(3));
            if (rule.actions.size() >= 3) {
                CHECK_EQ(rule.actions[0].type, std::string("add_category"));
                CHECK_EQ(rule.actions[0].scalar, std::string("动画/{category}"));
                CHECK_EQ(rule.actions[0].params.at("overwrite"), std::string("false"));
                CHECK_EQ(rule.actions[1].type, std::string("checking"));
                CHECK_EQ(rule.actions[1].params.at("basic_check"), std::string("filelist"));
                CHECK_EQ(rule.actions[1].params.at("with_reference.enabled"), std::string("true"));
                CHECK_EQ(rule.actions[1].params.at("with_reference.mode"), std::string("full-checking"));
                CHECK_EQ(rule.actions[2].type, std::string("add_tags"));
                CHECK_EQ(rule.actions[2].policy, std::string("retry"));
                CHECK_EQ(rule.actions[2].retries, 2);
                CHECK_EQ(rule.actions[2].backoff, 5.0);
            }
        }
    }

    // Grouping config validation + defaults/override parsing.
    CHECK(has_error(validate_text(R"({"config":{"grouping":{"enabled":"maybe"}}})"), "config.grouping.enabled"));
    CHECK(has_error(validate_text(R"({"config":{"grouping":{"check_missing_files":"maybe"}}})"),
                    "config.grouping.check_missing_files"));
    CHECK(has_error(validate_text(R"({"config":{"grouping":{"cross_group_conflict_check":"maybe"}}})"),
                    "config.grouping.cross_group_conflict_check"));
    CHECK(has_error(validate_text(R"({"config":{"grouping":{"missing_tag":""}}})"), "config.grouping.missing_tag"));
    CHECK(has_error(validate_text(R"({"config":{"grouping":{"missing_tag":5}}})"), "config.grouping.missing_tag"));
    CHECK(validate_text(R"({"config":{"grouping":{"enabled":"false","check_missing_files":false,"missing_tag":"LOST","cross_group_conflict_check":"true"}}})")
              .empty());
    {
        const auto grouping_yaml = base / "grouping_defaults.yml";
        std::ofstream out(grouping_yaml, std::ios::binary);
        out << "config:\n"
            << "  grouping: {}\n";
        out.close();
        auto loaded = auto_qb::config_runtime::load_config_file(grouping_yaml.string());
        CHECK(loaded.errors.empty());
        CHECK(loaded.config != nullptr);
        if (loaded.config) {
            CHECK(loaded.config->grouping.enabled);
            CHECK(loaded.config->grouping.check_missing_files);
            CHECK_EQ(loaded.config->grouping.missing_tag, std::string("MISSING"));
            CHECK(!loaded.config->grouping.cross_group_conflict_check);
        }

        const auto grouping_override_yaml = base / "grouping_override.yml";
        std::ofstream out2(grouping_override_yaml, std::ios::binary);
        out2 << "config:\n"
             << "  grouping:\n"
             << "    enabled: false\n"
             << "    check_missing_files: false\n"
             << "    missing_tag: LOST\n"
             << "    cross_group_conflict_check: true\n";
        out2.close();
        auto loaded2 = auto_qb::config_runtime::load_config_file(grouping_override_yaml.string());
        CHECK(loaded2.errors.empty());
        CHECK(loaded2.config != nullptr);
        if (loaded2.config) {
            CHECK(!loaded2.config->grouping.enabled);
            CHECK(!loaded2.config->grouping.check_missing_files);
            CHECK_EQ(loaded2.config->grouping.missing_tag, std::string("LOST"));
            CHECK(loaded2.config->grouping.cross_group_conflict_check);
        }
    }

    // Relocate config validation + defaults/override parsing.
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"enabled":"maybe"}}})"), "config.relocate.enabled"));
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"alias_file_threshold":0}}})"),
                    "config.relocate.alias_file_threshold"));
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"alias_file_threshold":20,"hard_max_links":10}}})"),
                    "config.relocate"));
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"verify":"bad"}}})"), "config.relocate.verify"));
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"verify":5}}})"), "config.relocate.verify"));
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"move_stall_timeout":0}}})"),
                    "config.relocate.move_stall_timeout"));
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"move_warn_after":"0S"}}})"),
                    "config.relocate.move_warn_after"));
    {
        const auto warn_zero = validate_text(R"({"config":{"relocate":{"move_warn_after":"0S"}}})");
        CHECK(has_error(warn_zero, "config.relocate.move_warn_after"));
        CHECK(has_error(warn_zero, "必须为正时间"));
    }
    {
        const auto warn_negative = validate_text(R"({"config":{"relocate":{"move_warn_after":"-5S"}}})");
        CHECK(has_error(warn_negative, "config.relocate.move_warn_after"));
        CHECK(has_error(warn_negative, "无效时间格式"));
    }
    {
        const auto warn_bad = validate_text(R"({"config":{"relocate":{"move_warn_after":"bad"}}})");
        CHECK(has_error(warn_bad, "config.relocate.move_warn_after"));
        CHECK(has_error(warn_bad, "无效时间格式"));
    }
    CHECK(validate_text(R"({"config":{"relocate":{"move_warn_after":"90S"}}})").empty());
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"low_space_warn":"bad"}}})"),
                    "config.relocate.low_space_warn"));
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"pending_tag":"not-reserved"}}})"),
                    "config.relocate.pending_tag"));
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"pending_tag":"zRelocate,A"}}})"),
                    "config.relocate.pending_tag"));
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"pending_tag":5}}})"),
                    "config.relocate.pending_tag"));
    CHECK(has_error(validate_text(R"({"config":{"relocate":{"bt_backup":5}}})"),
                    "config.relocate.bt_backup"));
    CHECK(validate_text(R"({"config":{"relocate":{"enabled":"true","alias_file_threshold":4,"hard_max_links":10,"verify":" sample ","allow_uac":false,"move_stall_timeout":"5m","move_warn_after":"1h","low_space_warn":"2GiB","assume_shared":true,"pending_tag":"zRelocatePending","bt_backup":"/data/BT_backup","foreign_torrent":false}}})")
              .empty());
    {
        const auto relocate_defaults_yaml = base / "relocate_defaults.yml";
        std::ofstream out(relocate_defaults_yaml, std::ios::binary);
        out << "config:\n"
            << "  relocate: {}\n";
        out.close();
        auto loaded = auto_qb::config_runtime::load_config_file(relocate_defaults_yaml.string());
        CHECK(loaded.errors.empty());
        CHECK(loaded.config != nullptr);
        if (loaded.config) {
            const auto& r = loaded.config->relocate;
            CHECK(!r.enabled);
            CHECK_EQ(r.alias_file_threshold, 8);
            CHECK_EQ(r.hard_max_links, 2000);
            CHECK_EQ(r.verify, std::string("size"));
            CHECK(r.allow_uac);
            CHECK_EQ(r.move_stall_timeout, 600.0);
            CHECK_EQ(r.move_warn_after, 7200.0);
            CHECK_EQ(r.low_space_warn, static_cast<std::int64_t>(10LL * 1024 * 1024 * 1024));
            CHECK(!r.assume_shared);
            CHECK_EQ(r.pending_tag, std::string(""));
            CHECK_EQ(r.bt_backup, std::string(""));
            CHECK(r.foreign_torrent);
        }

        const auto relocate_override_yaml = base / "relocate_override.yml";
        std::ofstream out2(relocate_override_yaml, std::ios::binary);
        out2 << "config:\n"
             << "  relocate:\n"
             << "    enabled: true\n"
             << "    alias_file_threshold: 4\n"
             << "    hard_max_links: 10\n"
             << "    verify: SAMPLE\n"
             << "    allow_uac: false\n"
             << "    move_stall_timeout: 5m\n"
             << "    move_warn_after: 1h\n"
             << "    low_space_warn: 2GiB\n"
             << "    assume_shared: true\n"
             << "    pending_tag: zRelocatePending\n"
             << "    bt_backup: /data/BT_backup\n"
             << "    foreign_torrent: false\n";
        out2.close();
        auto loaded2 = auto_qb::config_runtime::load_config_file(relocate_override_yaml.string());
        CHECK(loaded2.errors.empty());
        CHECK(loaded2.config != nullptr);
        if (loaded2.config) {
            const auto& r = loaded2.config->relocate;
            CHECK(r.enabled);
            CHECK_EQ(r.alias_file_threshold, 4);
            CHECK_EQ(r.hard_max_links, 10);
            CHECK_EQ(r.verify, std::string("sample"));
            CHECK(!r.allow_uac);
            CHECK_EQ(r.move_stall_timeout, 300.0);
            CHECK_EQ(r.move_warn_after, 3600.0);
            CHECK_EQ(r.low_space_warn, static_cast<std::int64_t>(2LL * 1024 * 1024 * 1024));
            CHECK(r.assume_shared);
            CHECK_EQ(r.pending_tag, std::string("zRelocatePending"));
            CHECK_EQ(r.bt_backup, std::string("/data/BT_backup"));
            CHECK(!r.foreign_torrent);
        }
    }

    // F18: on_error 省略或只给部分字段时，加载层缺省策略/重试/退避必须精确锁定。
    const auto on_error_yaml = base / "rules_on_error_defaults.yml";
    {
        std::ofstream out(on_error_yaml, std::ios::binary);
        out << "config:\n"
            << "  my_rules:\n"
            << "    r_on_error_defaults:\n"
            << "      trigger: on_torrent_added\n"
            << "      actions:\n"
            << "        - type: add_tags\n"
            << "          params:\n"
            << "            tags: [a]\n"
            << "        - type: add_tags\n"
            << "          params:\n"
            << "            tags: [b]\n"
            << "          on_error:\n"
            << "            policy: continue\n"
            << "        - type: add_tags\n"
            << "          params:\n"
            << "            tags: [c]\n"
            << "          on_error:\n"
            << "            retries: 5\n";
    }
    auto on_error_loaded = auto_qb::config_runtime::load_config_file(on_error_yaml.string());
    if (!on_error_loaded.errors.empty()) {
        for (const auto& err : on_error_loaded.errors) std::fprintf(stderr, "on_error load error: %s\n", err.c_str());
    }
    CHECK_EQ(on_error_loaded.errors.size(), static_cast<std::size_t>(0));
    CHECK(on_error_loaded.config != nullptr);
    if (on_error_loaded.config && !on_error_loaded.config->rules.empty()) {
        const auto& actions = on_error_loaded.config->rules[0].actions;
        CHECK_EQ(actions.size(), static_cast<std::size_t>(3));
        if (actions.size() >= 3) {
            CHECK_EQ(actions[0].policy, std::string("stop"));
            CHECK_EQ(actions[0].retries, 3);
            CHECK_EQ(actions[0].backoff, 60.0);
            CHECK_EQ(actions[1].policy, std::string("continue"));
            CHECK_EQ(actions[1].retries, 3);
            CHECK_EQ(actions[1].backoff, 60.0);
            CHECK_EQ(actions[2].policy, std::string("stop"));
            CHECK_EQ(actions[2].retries, 5);
            CHECK_EQ(actions[2].backoff, 60.0);
        }
    }

    // r1 F2-F6: notify time/level/channel contracts and web layout contracts.
    {
        const auto parse_notify = [](const std::string& json) {
            return auto_qb::config_runtime::parse_notify_config(Json::parse(json));
        };
        CHECK_EQ(parse_notify(R"({"dedup_window":0})").dedup_window_seconds, 0.0);
        CHECK_EQ(parse_notify(R"({"dedup_window":0.0})").dedup_window_seconds, 0.0);
        CHECK_EQ(parse_notify(R"({"dedup_window":" 0 "})").dedup_window_seconds, 0.0);
        CHECK_EQ(parse_notify(R"({"dedup_window":"0S"})").dedup_window_seconds, 0.0);

        CHECK(validate_text(R"({"config":{"notify":{"dedup_window":0}}})").empty());
        CHECK(validate_text(R"({"config":{"notify":{"dedup_window":"0"}}})").empty());
        CHECK(validate_text(R"({"config":{"notify":{"dedup_window":"0S"}}})").empty());
        CHECK(has_error(
            validate_text(R"({"config":{"notify":{"dedup_window":"zero"}}})"),
            "config.notify.dedup_window"));

        CHECK(validate_text(R"({"config":{"notify":{"quiet_hours":""}}})").empty());
        CHECK(validate_text(R"({"config":{"notify":{"quiet_hours":" 22:00-08:00 "}}})")
                  .empty());
        CHECK(has_error(
            validate_text(R"({"config":{"notify":{"quiet_hours":"24:00-08:00"}}})"),
            "config.notify.quiet_hours"));
        CHECK(has_error(
            validate_text(R"({"config":{"notify":{"quiet_hours":"2200-0800"}}})"),
            "config.notify.quiet_hours"));
        CHECK(has_error(
            validate_text(R"({"config":{"notify":{"quiet_hours":2200}}})"),
            "config.notify.quiet_hours"));

        for (const char* level : {"DEBUG", "CRITICAL"}) {
            Json document;
            document["config"]["notify"]["min_level"] = level;
            const auto errors =
                auto_qb::config_runtime::validate_config(document);
            CHECK(!errors.empty());
            CHECK(has_error(errors, "INFO/WARNING/ERROR"));
        }
        CHECK(validate_text(
            R"({"config":{"notify":{"min_level":"WARNING"}}})").empty());

        const auto valid_channels = validate_text(R"({
          "config":{"notify":{"channels":[
            {"platform":{"sound":"default"}},
            {"type":"platform","options":{"sound":"default"}}
          ]}}})");
        CHECK(valid_channels.empty());

        CHECK(has_error(
            validate_text(R"({"config":{"notify":{"channels":["platform"]}}})"),
            "config.notify.channels[0]"));
        CHECK(has_error(
            validate_text(R"({"config":{"notify":{"channels":[{"discord":{}}]}}})"),
            "未知渠道 'discord'"));
        CHECK(has_error(
            validate_text(R"({"config":{"notify":{"channels":[{"platform":{},"extra":{}}]}}})"),
            "必须是单键渠道映射"));
        CHECK(has_error(
            validate_text(R"({"config":{"notify":{"channels":[{"type":"discord"}]}}})"),
            "未知渠道类型"));
        CHECK(has_error(
            validate_text(R"({"config":{"notify":{"channels":[{"type":"platform","options":"x"}]}}})"),
            ".options"));

        const auto legacy_unknown = parse_notify(R"({"channels":[{"discord":{}}]})");
        CHECK(legacy_unknown.channels.empty());
        const auto type_unknown =
            parse_notify(R"({"channels":[{"type":"discord","options":{}}]})");
        CHECK(type_unknown.channels.empty());

        const auto valid_ctx = validate_text(R"({
          "config":{"web":{"ctx_menu":{
            "main":{
              "order":["torrents","sep:---"],
              "hidden":[]
            },
            "submenu":{
              "order":["a"],
              "hidden":["b"],
              "sub":{"order":["c"]}
            }
          }}}})");
        CHECK(valid_ctx.empty());

        CHECK(has_error(
            validate_text(R"({"config":{"web":{"ctx_menu":{"main":"x"}}}})"),
            "config.web.ctx_menu.main"));
        CHECK(has_error(
            validate_text(R"({"config":{"web":{"ctx_menu":{"main":{"order":"a"}}}}})"),
            ".order"));
        CHECK(has_error(
            validate_text(R"({"config":{"web":{"ctx_menu":{"main":{"order":["a:b"]}}}}})"),
            "sep:"));
        CHECK(has_error(
            validate_text(R"({"config":{"web":{"ctx_menu":{"main":{"sub":{"hidden":[],"bogus":1}}}}}})"),
            "config.web.ctx_menu.main.sub"));

        const auto valid_markers = validate_text(R"({
          "config":{"web":{"visual_markers":{"markers":[{
            "source":"tag",
            "value":"movie",
            "name":"Movie",
            "color":"1",
            "effect":"background",
            "icon":"i-tag"
          }]}}}})");
        CHECK(valid_markers.empty());

        CHECK(has_error(
            validate_text(R"({"config":{"web":{"visual_markers":{"markers":[{"source":"bad","value":"x","name":"X","color":"1"}]}}}})"),
            "source"));
        CHECK(has_error(
            validate_text(R"({"config":{"web":{"visual_markers":{"markers":[{"source":"tag","value":"x","name":"X","color":"9"}]}}}})"),
            "色号非法"));
        CHECK(has_error(
            validate_text(R"({"config":{"web":{"visual_markers":{"markers":[{"source":"tag","value":"x","name":"X","color":"1","effect":"border"}]}}}})"),
            "effect"));
        CHECK(has_error(
            validate_text(R"({"config":{"web":{"visual_markers":{"markers":[{"source":"tag","value":"x","name":"X","color":"1","icon":"not-an-icon"}]}}}})"),
            "图标非法"));
        CHECK(has_error(
            validate_text(R"({"config":{"web":{"visual_markers":{"markers":[
              {"source":"tag","value":"x","name":"X","color":"1"},
              {"source":"tag","value":"x","name":"Y","color":"2"}
            ]}}}})"),
            "重复"));
        CHECK(has_error(
            validate_text(R"({"config":{"web":{"visual_markers":{"markers":[{"source":"tag","value":"x","name":"X","color":"1","bogus":1}]}}}})"),
            "未知键"));
    }

    // ---- HR 站点绑定 / 校验 parity(issue cpp-hr-site-check-display-unwired) ----
    // 合法: btschool 档案域 pt.btschool.club 与 tracker 唯一交集命中, 绑定派生成功。
    {
        const auto ok_yaml = base / "hr_binding_ok.yml";
        std::ofstream out(ok_yaml, std::ios::binary);
        out << "config:\n"
            << "  trackers:\n"
            << "    bt:\n"
            << "      domains: [pt.btschool.club]\n"
            << "      hr:\n"
            << "        required_seeding_time: \"3D\"\n"
            << "        add_tag: \"HR-${required_seeding_time}\"\n"
            << "  hr_check:\n"
            << "    sites:\n"
            << "      btschool:\n"
            << "        enabled: true\n";
        out.close();
        auto loaded = auto_qb::config_runtime::load_config_file(ok_yaml.string());
        CHECK(loaded.errors.empty());
        CHECK(loaded.config != nullptr);
        if (loaded.config) {
            CHECK_EQ(loaded.config->trackers.size(), 1U);
            const auto& t = loaded.config->trackers[0];
            CHECK(t.hr_check.has_value());
            if (t.hr_check) {
                CHECK_EQ(t.hr_check->tracker, std::string("bt"));
                CHECK_EQ(t.hr_check->adapter, std::string("btschool"));
                CHECK_EQ(t.hr_check->hr_page_url, std::string("https://pt.btschool.club/myhr.php"));
                CHECK_EQ(t.hr_check->listing, std::string("list"));
                CHECK_EQ(t.hr_check->required_seeding_time, 3.0 * 86400.0);
            }
        }
    }

    // 显式 tracker 优先于域交集: bt2 域不匹配档案, 但显式指定后绑定到 bt2。
    {
        const auto explicit_yaml = base / "hr_binding_explicit.yml";
        std::ofstream out(explicit_yaml, std::ios::binary);
        out << "config:\n"
            << "  trackers:\n"
            << "    bt:\n"
            << "      domains: [pt.btschool.club]\n"
            << "      hr:\n"
            << "        required_seeding_time: \"3D\"\n"
            << "    bt2:\n"
            << "      domains: [other.example]\n"
            << "      hr:\n"
            << "        required_seeding_time: \"3D\"\n"
            << "  hr_check:\n"
            << "    sites:\n"
            << "      btschool:\n"
            << "        enabled: true\n"
            << "        tracker: bt2\n";
        out.close();
        auto loaded = auto_qb::config_runtime::load_config_file(explicit_yaml.string());
        CHECK(loaded.errors.empty());
        CHECK(loaded.config != nullptr);
        if (loaded.config) {
            CHECK_EQ(loaded.config->trackers.size(), 2U);
            CHECK(!loaded.config->trackers[0].hr_check.has_value());
            CHECK(loaded.config->trackers[1].hr_check.has_value());
            if (loaded.config->trackers[1].hr_check) {
                CHECK_EQ(loaded.config->trackers[1].hr_check->tracker, std::string("bt2"));
            }
        }
    }

    // 全局输出字段回退 + raw 字符串 strip/upper: 站点缺 add_tag 回落全局; 站点显式覆盖。
    {
        const auto fallback_yaml = base / "hr_binding_fallback.yml";
        std::ofstream out(fallback_yaml, std::ios::binary);
        out << "config:\n"
            << "  hr:\n"
            << "    add_tag: \"G-${required_seeding_time}\"\n"
            << "  trackers:\n"
            << "    fall:\n"
            << "      domains: [fall.example]\n"
            << "      hr:\n"
            << "        required_seeding_time: \" 3d \"\n"
            << "    loc:\n"
            << "      domains: [loc.example]\n"
            << "      hr:\n"
            << "        required_seeding_time: \"12H\"\n"
            << "        add_tag: \"L-${required_seeding_time}\"\n";
        out.close();
        auto loaded = auto_qb::config_runtime::load_config_file(fallback_yaml.string());
        CHECK(loaded.errors.empty());
        CHECK(loaded.config != nullptr);
        if (loaded.config) {
            const auto& fall = loaded.config->trackers[0];
            CHECK_EQ(fall.hr.required_seeding_time_raw, std::string("3D"));
            CHECK_EQ(fall.hr.add_tag, std::string("G-${required_seeding_time}"));
            const auto& loc = loaded.config->trackers[1];
            CHECK_EQ(loc.hr.required_seeding_time_raw, std::string("12H"));
            CHECK_EQ(loc.hr.add_tag, std::string("L-${required_seeding_time}"));
        }
    }

    // 非法配置: 未登记档案 id。
    CHECK(has_error(validate_text(R"({"config":{"hr_check":{"sites":{"foo":{"enabled":true}}}}})"),
                    "未支持的站点档案"));
    // 非法配置: 站点条目出现页面事实键(未知键)。
    CHECK(has_error(validate_text(R"({"config":{"hr_check":{"sites":{"btschool":{"enabled":true,"adapter":"x"}}}}})"),
                    "未知键"));
    // 非法配置: 显式 tracker 不存在。
    CHECK(has_error(
        validate_text(R"({"config":{"trackers":{"bt":{"domains":["x"],"hr":{"required_seeding_time":"3D"}}},"hr_check":{"sites":{"btschool":{"enabled":true,"tracker":"nope"}}}}})"),
        "站点配置 'nope' 不存在"));
    // 非法配置: 默认域交集 0 命中。
    CHECK(has_error(
        validate_text(R"({"config":{"trackers":{"bt":{"domains":["other.example"],"hr":{"required_seeding_time":"3D"}}},"hr_check":{"sites":{"btschool":{"enabled":true}}}}})"),
        "默认映射未命中"));
    // 非法配置: 默认域交集多命中。
    CHECK(has_error(
        validate_text(R"({"config":{"trackers":{"bt1":{"domains":["pt.btschool.club"],"hr":{"required_seeding_time":"3D"}},"bt2":{"domains":["pt.btschool.club"],"hr":{"required_seeding_time":"3D"}}},"hr_check":{"sites":{"btschool":{"enabled":true}}}}})"),
        "命中多个站点"));
    // 非法配置: 已绑定站点缺 hr 段。
    CHECK(has_error(
        validate_text(R"({"config":{"trackers":{"bt":{"domains":["pt.btschool.club"]}},"hr_check":{"sites":{"btschool":{"enabled":true}}}}})"),
        "未配置 hr 段"));
    // 回归: 旧 trackers.<名>.hr_check 废除路径仍拒绝。
    CHECK(has_error(
        validate_text(R"({"config":{"trackers":{"bt":{"domains":["x"],"hr_check":{"enabled":true}}}}})"),
        "废除"));
    // 非法配置: idle 比 refresh 快。
    CHECK(has_error(
        validate_text(R"({"config":{"hr_check":{"sites":{"btschool":{"enabled":true,"refresh_interval":"24H","idle_refresh_interval":"1H"}}}}})"),
        "须 >= refresh_interval"));
    // 非法配置: refresh 低于 60s 下限。
    CHECK(has_error(
        validate_text(R"({"config":{"hr_check":{"sites":{"btschool":{"enabled":true,"refresh_interval":"30S"}}}}})"),
        "须 >= 60s"));
    // 非法配置: tracker 非字符串。
    CHECK(has_error(
        validate_text(R"({"config":{"hr_check":{"sites":{"btschool":{"enabled":true,"tracker":5}}}}})"),
        "必须是字符串"));

    // F7: 同一 tracker 被两个 enabled 站点档案重复绑定 → 报「已被条目…绑定」。
    CHECK(has_error(
        validate_text(R"({"config":{"trackers":{"bt":{"domains":["x.example"],"hr":{"required_seeding_time":"3D"}}},"hr_check":{"sites":{"btschool":{"enabled":true,"tracker":"bt"},"carpt":{"enabled":true,"tracker":"bt"}}}}})"),
        "已被条目"));

    // F8: refresh/idle 间隔超出 30 天上限(31D)报上界错误。
    CHECK(has_error(
        validate_text(R"({"config":{"hr_check":{"sites":{"btschool":{"enabled":true,"refresh_interval":"31D"}}}}})"),
        "须 <= 2592000s"));
    CHECK(has_error(
        validate_text(R"({"config":{"hr_check":{"sites":{"btschool":{"enabled":true,"idle_refresh_interval":"31D"}}}}})"),
        "须 <= 2592000s"));

    // F9: 子域后缀匹配命中档案域(配置级接受, 不产生默认映射未命中); 无关域不命中。
    {
        const auto child_yaml = base / "hr_domain_child.yml";
        std::ofstream out(child_yaml, std::ios::binary);
        out << "config:\n"
            << "  trackers:\n"
            << "    bt:\n"
            << "      domains: [a.pt.btschool.club]\n"
            << "      hr:\n"
            << "        required_seeding_time: \"3D\"\n"
            << "  hr_check:\n"
            << "    sites:\n"
            << "      btschool:\n"
            << "        enabled: true\n";
        out.close();
        auto child = auto_qb::config_runtime::load_config_file(child_yaml.string());
        CHECK(child.errors.empty());
        CHECK(child.config != nullptr);
        if (child.config) {
            CHECK_EQ(child.config->trackers.size(), 1U);
            CHECK(child.config->trackers[0].hr_check.has_value());
        }
    }
    CHECK(has_error(
        validate_text(R"({"config":{"trackers":{"bt":{"domains":["other.club"],"hr":{"required_seeding_time":"3D"}}},"hr_check":{"sites":{"btschool":{"enabled":true}}}}})"),
        "默认映射未命中"));

    // F9: domain_matches 双向子域后缀直接用例(精确 / tracker 子域 / 反向 preset 子域 / 不命中 / 空)。
    CHECK(auto_qb::config_runtime::domain_matches("pt.btschool.club", "pt.btschool.club"));
    CHECK(auto_qb::config_runtime::domain_matches("a.pt.btschool.club", "pt.btschool.club"));
    CHECK(auto_qb::config_runtime::domain_matches("btschool.club", "pt.btschool.club"));
    CHECK(!auto_qb::config_runtime::domain_matches("other.club", "pt.btschool.club"));
    CHECK(!auto_qb::config_runtime::domain_matches("", "pt.btschool.club"));

    return auto_qb::test::finish("config_validation");
}