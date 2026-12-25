#include "test_framework.hpp"

#include <string>

#include "auto_qb/config_runtime/config.hpp"

int main() {
    using auto_qb::config_runtime::parse_notify_config;
    using auto_qb::config_runtime::parse_transfer_config;
    using auto_qb::config_runtime::parse_web_config;
    using auto_qb::platform::Json;

    // Non-object and missing target arrays keep the empty default vector.
    CHECK(parse_transfer_config(Json::parse("[]")).targets.empty());
    CHECK(parse_transfer_config(Json::parse(R"({"targets":{}})")).targets.empty());

    const Json transfer = Json::parse(R"({
      "targets": [
        "scalar",
        {
          "name": 123,
          "type": 456,
          "base_url": true,
          "username": "u",
          "password": null,
          "api_key": 789,
          "enabled": "true",
          "skip_check": "false",
          "after_state": 9,
          "fields": {
            "save_path": "false",
            "category": true,
            "unknown": true
          },
          "path_map": [
            "bad-entry",
            {"from": "/old", "to": "/new"},
            {"from": 42}
          ]
        },
        {"name": "second", "after_state": "deleted"}
      ]
    })");
    const auto targets = parse_transfer_config(transfer).targets;
    CHECK_EQ(targets.size(), 2U);
    CHECK_EQ(targets[0].name, std::string("123"));
    CHECK_EQ(targets[0].type, std::string("qb"));  // non-string type keeps parser default.
    CHECK_EQ(targets[0].base_url, std::string("True"));
    CHECK_EQ(targets[0].username, std::string("u"));
    CHECK_EQ(targets[0].password, std::string("None"));  // explicit null is Python str(None).

    CHECK_EQ(targets[0].api_key, std::string("789"));
    CHECK(targets[0].enabled);
    CHECK(!targets[0].skip_check);
    CHECK_EQ(targets[0].after_state, std::string("keep"));  // non-string is ignored
    CHECK(!targets[0].fields.at("save_path"));
    CHECK(targets[0].fields.at("category"));
    CHECK(targets[0].fields.at("tags"));  // other defaults remain true
    CHECK(targets[0].fields.at("super_seeding") == false);
    CHECK_EQ(targets[0].path_map.size(), 2U);
    CHECK_EQ(targets[0].path_map[0].from, std::string("/old"));
    CHECK_EQ(targets[0].path_map[0].to, std::string("/new"));
    CHECK_EQ(targets[0].path_map[1].from, std::string("42"));
    CHECK(targets[0].path_map[1].to.empty());
    CHECK_EQ(targets[1].after_state, std::string("deleted"));
    CHECK(targets[1].path_map.empty());

    const Json web = Json::parse(R"({
      "enabled": "yes",
      "host": " 0.0.0.0 ",
      "port": "8081",
      "token": "secret-token",
      "skip_local_verify": 1,
      "skip_check_menu": "false",
      "ctx_menu": {"order": ["a"], "hidden": true},
      "transfer": {"targets": [{"name": "from-web", "base_url": "http://x"}]}
    })");
    const auto web_view = parse_web_config(web);
    CHECK(web_view.enabled);
    CHECK_EQ(web_view.host, std::string("0.0.0.0"));
    CHECK_EQ(web_view.port, 8081);
    CHECK_EQ(web_view.token, std::string("secret-token"));
    CHECK(web_view.skip_local_verify);
    CHECK(!web_view.skip_check_menu);
    CHECK(web_view.ctx_menu_json.find("\"order\"") != std::string::npos);
    CHECK_EQ(web_view.transfer.targets.size(), 1U);
    CHECK_EQ(web_view.transfer.targets[0].name, std::string("from-web"));

    const auto bad_web = parse_web_config(Json::parse(R"({
      "host": 123,
      "port": "not-a-number",
      "ctx_menu": null,
      "transfer": []
    })"));
    CHECK_EQ(bad_web.host, std::string("127.0.0.1"));
    CHECK_EQ(bad_web.port, 8080);
    CHECK(bad_web.ctx_menu_json.empty());
    CHECK(bad_web.transfer.targets.empty());

    const Json notify = Json::parse(R"({
      "enabled": "on",
      "min_level": " info ",
      "quiet_hours": "22:00-08:00",
      "max_per_hour": 42,
      "dedup_window": "2m",
      "channels": [
        {"type": "platform", "options": {"url": "http://x", "enabled": true, "count": 3}},
        {"type": "unknown", "options": {"x": 1}},
        {"type": "platform", "options": []},
        "scalar",
        {"platform": {"url": "legacy"}}
      ]
    })");
    const auto notify_view = parse_notify_config(notify);
    CHECK(notify_view.enabled);
    CHECK_EQ(notify_view.min_level, std::string("INFO"));
    CHECK_EQ(notify_view.quiet_hours, std::string("22:00-08:00"));
    CHECK_EQ(notify_view.max_per_hour, 42);
    CHECK_EQ(notify_view.dedup_window_seconds, 120.0);
    CHECK_EQ(notify_view.channels.size(), 2U);
    CHECK_EQ(notify_view.channels[0].type, std::string("platform"));
    CHECK_EQ(notify_view.channels[0].options.at("url"), std::string("http://x"));
    CHECK_EQ(notify_view.channels[0].options.at("enabled"), std::string("true"));
    CHECK_EQ(notify_view.channels[0].options.at("count"), std::string("3"));
    CHECK_EQ(notify_view.channels[1].type, std::string("platform"));
    CHECK_EQ(notify_view.channels[1].options.at("url"), std::string("legacy"));

    const auto zero_duration = parse_notify_config(Json::parse(
        R"({"dedup_window": "0", "channels": []})"));
    CHECK_EQ(zero_duration.dedup_window_seconds, 0.0);
    CHECK(zero_duration.channels.empty());

    const auto numeric_duration = parse_notify_config(Json::parse(
        R"({"dedup_window": 12.5, "max_per_hour": 42.9})"));
    CHECK_EQ(numeric_duration.dedup_window_seconds, 12.5);
    CHECK_EQ(numeric_duration.max_per_hour, 20);  // non-integer is ignored.

    const auto invalid_duration = parse_notify_config(Json::parse(
        R"({"dedup_window": "not-a-duration"})"));
    CHECK_EQ(invalid_duration.dedup_window_seconds, 600.0);

    const auto nonobject_notify = parse_notify_config(Json::parse("[]"));
    CHECK(!nonobject_notify.enabled);
    CHECK_EQ(nonobject_notify.min_level, std::string("ERROR"));
    CHECK_EQ(nonobject_notify.dedup_window_seconds, 600.0);
    CHECK_EQ(nonobject_notify.channels.size(), 1U);

    return auto_qb::test::failures() == 0 ? 0 : 1;
}
