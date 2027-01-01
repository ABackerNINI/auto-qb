#include "test_framework.hpp"

#include <iostream>
#include <string>
#include <utility>
#include <vector>

#include "auto_qb/config_runtime/config.hpp"

namespace {

using auto_qb::config_runtime::validate_config;
using auto_qb::platform::Json;

struct ValidationCase {
    std::string name;
    std::string root;
    std::string expected;
};

bool has_error(const std::vector<std::string>& errors, const std::string& needle) {
    for (const auto& error : errors) {
        if (error.find(needle) != std::string::npos) return true;
    }
    return false;
}

void run_cases(const std::vector<ValidationCase>& cases) {
    for (const auto& item : cases) {
        Json root;
        try {
            root = Json::parse(item.root);
        } catch (const std::exception& e) {
            std::cerr << "[FAIL] invalid JSON for " << item.name << ": " << e.what() << '\n';
            CHECK(false);
            continue;
        }
        const auto errors = validate_config(root);
        if (!has_error(errors, item.expected)) {
            std::cerr << "[FAIL] " << item.name << " missing expected error: " << item.expected << '\n';
            for (const auto& error : errors) std::cerr << "       " << error << '\n';
            CHECK(false);
        }
    }
}

void test_top_level_and_scalars() {
    std::vector<ValidationCase> cases = {
        {"root array", "[]", "根节点"},
        {"root unknown", R"({"unknown":1})", "根节点"},
        {"config array", R"({"config":[]})", "config: 必须是字典"},
        {"unknown config key", R"({"config":{"bogus":1}})", "未知键"},
        {"main tick type", R"({"config":{"main_tick":"x"}})", "config.main_tick"},
        {"main tick range", R"({"config":{"main_tick":0}})", "config.main_tick"},
        {"sync interval range", R"({"config":{"sync_interval":99999}})", "config.sync_interval"},
        {"state interval invalid", R"({"config":{"state_save_interval":"10s"}})", "config.state_save_interval"},
        {"state interval too short", R"({"config":{"state_save_interval":"10s"}})", ">= 30"},
        {"max tasks text", R"({"config":{"max_tasks_per_tick":"x"}})", "max_tasks_per_tick"},
        {"max tasks zero", R"({"config":{"max_tasks_per_tick":0}})", "须 >= 1"},
        {"max tasks too high", R"({"config":{"max_tasks_per_tick":501}})", "须 <= 500"},
        {"interval bad unit", R"({"config":{"interval":"1x"}})", "config.interval"},
        {"empty state file", R"({"config":{"state_file":"   "}})", "state_file"},
        {"schema text", R"({"config":{"schema_version":"x"}})", "schema_version"},
        {"schema zero", R"({"config":{"schema_version":0}})", "须 >= 1"},
        {"bad bool", R"({"config":{"remove_similar_tags":"maybe"}})", "remove_similar_tags"},
        {"bad maintenance mode", R"({"config":{"maintenance_tag_mode":"weekly"}})", "maintenance_tag_mode"},
        {"episode parent", R"({"config":{"add_episode_tags":[]}})", "add_episode_tags"},
        {"episode bool", R"({"config":{"add_episode_tags":{"enabled":"maybe"}}})", "add_episode_tags.enabled"},
        {"episode empty tag", R"({"config":{"add_episode_tags":{"add_tag_single":" "}}})", "add_tag_single"},
    };
    run_cases(cases);
}

void test_known_sections() {
    std::vector<ValidationCase> cases = {
        {"log parent", R"({"config":{"log":[]}})", "config.log"},
        {"log level", R"({"config":{"log":{"level":"TRACE"}}})", "config.log.level"},
        {"log size", R"({"config":{"log":{"max_bytes":"12KB"}}})", "max_bytes"},
        {"qb parent", R"({"config":{"qbittorrent":[]}})", "qbittorrent"},
        {"qb port", R"({"config":{"qbittorrent":{"port":70000}}})", "port"},
        {"qb username type", R"({"config":{"qbittorrent":{"username":1}}})", "username"},
        {"qb scheme", R"({"config":{"qbittorrent":{"host":"ftp://u:p@host"}}})", "scheme"},
        {"grouping parent", R"({"config":{"grouping":[]}})", "grouping"},
        {"grouping bool", R"({"config":{"grouping":{"enabled":"maybe"}}})", "grouping.enabled"},
        {"grouping missing tag", R"({"config":{"grouping":{"missing_tag":" "}}})", "missing_tag"},
        {"hr parent", R"({"config":{"hr":[]}})", "config.hr"},
        {"hr bool", R"({"config":{"hr":{"overwrite_category":"maybe"}}})", "overwrite_category"},
        {"hr regex", R"({"config":{"hr":{"exclude_tags":["regex:["]}}})", "非法正则"},
        {"hr string", R"({"config":{"hr":{"add_tag":3}}})", "add_tag"},
        {"fuse parent", R"({"config":{"download_fuse":[]}})", "download_fuse"},
        {"fuse speed unit", R"({"config":{"download_fuse":{"download_limit":"10MB/s"}}})", "iB单位"},
        {"fuse integer ticks", R"({"config":{"download_fuse":{"confirm_ticks":"x"}}})", "confirm_ticks"},
        {"fuse empty tag", R"({"config":{"download_fuse":{"fuse_tag":" "}}})", "fuse_tag"},
        {"fs parent", R"({"config":{"fs":[]}})", "config.fs"},
        {"fs map type", R"({"config":{"fs":{"path_map":{}}}})", "path_map"},
        {"fs mapping item", R"({"config":{"fs":{"path_map":["x"]}}})", "必须是字典"},
        {"fs mapping to", R"({"config":{"fs":{"path_map":[{"from":"/a","to":"relative"}]}}})", "to"},
        {"relocate parent", R"({"config":{"relocate":[]}})", "relocate"},
        {"relocate bool", R"({"config":{"relocate":{"enabled":"maybe"}}})", "relocate.enabled"},
        {"relocate int", R"({"config":{"relocate":{"hard_max_links":"x"}}})", "hard_max_links"},
        {"relocate int min", R"({"config":{"relocate":{"alias_file_threshold":0}}})", "须 >= 1"},
        {"relocate order", R"({"config":{"relocate":{"alias_file_threshold":10,"hard_max_links":2}}})", "不得大于"},
        {"relocate time", R"({"config":{"relocate":{"move_warn_after":"soon"}}})", "move_warn_after"},
        {"relocate size", R"({"config":{"relocate":{"low_space_warn":"x"}}})", "low_space_warn"},
        {"relocate negative", R"({"config":{"relocate":{"low_space_warn":"-1"}}})", "无效大小格式"},
        {"relocate verify type", R"({"config":{"relocate":{"verify":3}}})", "verify"},
        {"relocate verify value", R"({"config":{"relocate":{"verify":"hash"}}})", "size/sample"},
        {"relocate tag prefix", R"({"config":{"relocate":{"pending_tag":"other"}}})", "保留命名空间"},
        {"relocate tag comma", R"({"config":{"relocate":{"pending_tag":"zRelocate,a"}}})", "逗号"},
        {"relocate backup type", R"({"config":{"relocate":{"bt_backup":true}}})", "bt_backup"},
        {"notify parent", R"({"config":{"notify":[]}})", "notify"},
        {"notify level", R"({"config":{"notify":{"min_level":"TRACE"}}})", "min_level"},
        {"notify window", R"({"config":{"notify":{"quiet_hours":"25:00-26:00"}}})", "HH:MM-HH:MM"},
        {"notify int", R"({"config":{"notify":{"max_per_hour":"x"}}})", "max_per_hour"},
        {"notify zero", R"({"config":{"notify":{"max_per_hour":0}}})", "正整数"},
        {"notify high", R"({"config":{"notify":{"max_per_hour":101}}})", "<= 100"},
        {"notify dedup", R"({"config":{"notify":{"dedup_window":"x"}}})", "dedup_window"},
        {"notify empty channels", R"({"config":{"notify":{"channels":[]}}})", "非空列表"},
        {"notify scalar channel", R"({"config":{"notify":{"channels":["x"]}}})", "必须是字典"},
        {"notify bad type", R"({"config":{"notify":{"channels":[{"type":"email"}]}}})", "未知渠道类型"},
        {"notify options", R"({"config":{"notify":{"channels":[{"type":"platform","options":[]}]}}})", "options"},
        {"notify legacy unknown", R"({"config":{"notify":{"channels":[{"email":{}}]}}})", "未知渠道"},
        {"notify legacy value", R"({"config":{"notify":{"channels":[{"platform":"x"}]}}})", "必须是字典"},
        {"notify multi keys", R"({"config":{"notify":{"channels":[{"type":"platform","x":1}]}}})", "未知键"},
    };
    run_cases(cases);
}

void test_web_transfer() {
    std::vector<ValidationCase> cases = {
        {"web parent", R"({"config":{"web":[]}})", "config.web"},
        {"web host", R"({"config":{"web":{"host":" "}}})", "host"},
        {"web port", R"({"config":{"web":{"port":0}}})", "web.port"},
        {"web token type", R"({"config":{"web":{"token":1}}})", "token"},
        {"web token ascii", R"({"config":{"web":{"token":"密码"}}})", "ASCII"},
        {"transfer parent", R"({"config":{"web":{"transfer":[]}}})", "web.transfer"},
        {"transfer targets type", R"({"config":{"web":{"transfer":{"targets":{}}}}})", "targets"},
        {"transfer target scalar", R"({"config":{"web":{"transfer":{"targets":["x"]}}}})", "必须是字典"},
        {"transfer duplicate", R"({"config":{"web":{"transfer":{"targets":[
          {"name":"a","type":"qb"},{"name":"a","type":"tr"}]}}}})", "重名"},
        {"transfer type", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","type":"x"}]}}}})", "可选: qb/tr"},
        {"transfer url", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","base_url":"ftp://x"}]}}}})", "http(s) URL"},
        {"transfer enabled url", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","enabled":true}]}}}})", "必须配置"},
        {"transfer bool", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","enabled":"maybe"}]}}}})", "enabled"},
        {"transfer state", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","after_state":"x"}]}}}})", "keep/paused"},
        {"transfer skip", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","skip_check":"maybe"}]}}}})", "skip_check"},
        {"transfer fields type", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","fields":[]}]}}}})", "键:"},
        {"transfer field bool", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","fields":{"save_path":"maybe"}}]}}}})", "布尔值"},
        {"transfer lock", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","fields":{"save_path":false}}]}}}})", "锁死必开"},
        {"path map type", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","path_map":{}}]}}}})", "必须是列表"},
        {"path map item", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","path_map":["x"]}]}}}})", "{from, to}"},
        {"path map missing", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","path_map":[{"from":"/a"}]}]}}}})", "to"},
        {"path map type", R"({"config":{"web":{"transfer":{"targets":[{"name":"a","path_map":[{"from":1,"to":"/b"}]}]}}}})", "字符串"},
        {"visual marker parent", R"({"config":{"web":{"visual_markers":[]}}})", "markers"},
        {"visual marker entry", R"({"config":{"web":{"visual_markers":{"markers":["x"]}}}})", "必须是字典"},
        {"visual marker source", R"({"config":{"web":{"visual_markers":{"markers":[{"source":"x","value":"v","name":"n","color":"1"}]}}}})", "source"},
        {"visual marker value", R"({"config":{"web":{"visual_markers":{"markers":[{"source":"tag","name":"n","color":"1"}]}}}})", "匹配值"},
        {"visual marker name", R"({"config":{"web":{"visual_markers":{"markers":[{"source":"tag","value":"v","color":"1"}]}}}})", "显示名"},
        {"visual marker color", R"({"config":{"web":{"visual_markers":{"markers":[{"source":"tag","value":"v","name":"n","color":"9"}]}}}})", "色号"},
    };
    run_cases(cases);
}

void test_traffic_speed_and_hr_check() {
    std::vector<ValidationCase> cases = {
        {"traffic parent", R"({"config":{"qb_traffic":[]}})", "qb_traffic"},
        {"traffic multiplier", R"({"config":{"qb_traffic":{"sample_interval_multiplier":"2s"}}})", "整数倍数"},
        {"traffic flush", R"({"config":{"qb_traffic":{"flush_interval":"x"}}})", "flush_interval"},
        {"traffic source parent", R"({"config":{"traffic_source":[]}})", "traffic_source"},
        {"traffic monitor parent", R"({"config":{"traffic_source":{"traffic_monitor":[]}}})", "traffic_monitor"},
        {"global monitor parent", R"({"config":{"traffic_source":{"global_traffic_monitor":[]}}})", "global_traffic_monitor"},
        {"curve parent", R"({"config":{"global_speed_limit_curve":[]}})", "global_speed_limit_curve"},
        {"curve interval", R"({"config":{"global_speed_limit_curve":{"interval":"x"}}})", "interval"},
        {"curve empty", R"({"config":{"global_speed_limit_curve":{"curves":[]}}})", "非空列表"},
        {"curve item", R"({"config":{"global_speed_limit_curve":{"curves":[[]]}}})", "单项映射"},
        {"curve spec type", R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":1}]}}})", "curve 必须是字典"},
        {"curve period missing", R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{}}]}}})", "缺少 period"},
        {"curve period bad", R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"x"}}]}}})", "无效 period"},
        {"curve duplicate", R"({"config":{"global_speed_limit_curve":{"curves":[
          {"curve":{"period":"1D","upload_curve":[{"1MiB":{"upload_speed_limit":"1MiB/s"}}]}},
          {"curve":{"period":"1D","upload_curve":[{"1MiB":{"upload_speed_limit":"1MiB/s"}}]}}]}}})", "重复 period"},
        {"curve missing direction", R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"1D"}}]}}})", "需配置"},
        {"curve points empty", R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"1D","upload_curve":[]}}]}}})", "非空列表"},
        {"curve point shape", R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"1D","upload_curve":[1]}}]}}})", "单项映射"},
        {"curve threshold", R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"1D","upload_curve":[{"x":{"upload_speed_limit":"1MiB/s"}}]}}]}}})", "无效大小格式"},
        {"curve threshold zero", R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"1D","upload_curve":[{"0B":{"upload_speed_limit":"1MiB/s"}}]}}]}}})", "大于 0"},
        {"curve speed object", R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"1D","upload_curve":[{"1MiB":[]}]}}]}}})", "速度配置必须是字典"},
        {"curve unknown direction", R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"1D","upload_curve":[{"1MiB":{"x":"1MiB/s"}}]}}]}}})", "缺少 upload_speed_limit"},
        {"curve bad speed", R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"1D","upload_curve":[{"1MiB":{"upload_speed_limit":"x"}}]}}]}}})", "无效速度格式"},
        {"hr check parent", R"({"config":{"hr_check":[]}})", "hr_check"},
        {"hr check bool", R"({"config":{"hr_check":{"enabled":"maybe"}}})", "enabled"},
        {"hr check integer", R"({"config":{"hr_check":{"max_requests_per_day":"x"}}})", "必须是整数"},
        {"hr check zero", R"({"config":{"hr_check":{"max_pages_per_wave":0}}})", "须 >= 1"},
        {"hr window", R"({"config":{"hr_check":{"allow_window":"x"}}})", "HH:MM-HH:MM"},
        {"hr shared type", R"({"config":{"hr_check":{"shared_dir":3}}})", "shared_dir"},
        {"hr channel parent", R"({"config":{"hr_check":{"channel":[]}}})", "channel"},
        {"hr channel port", R"({"config":{"hr_check":{"channel":{"port":99999}}}})", "0-65535"},
        {"hr channel discovery", R"({"config":{"hr_check":{"channel":{"discovery_port":0}}}})", "1-65535"},
        {"hr sites parent", R"({"config":{"hr_check":{"sites":[]}}})", "sites"},
        {"hr site id", R"({"config":{"hr_check":{"sites":{"bad id":{}}}}})", "站点 ID 非法"},
        {"hr site item", R"({"config":{"hr_check":{"sites":{"btschool":[]}}}})", "必须是字典"},
        {"hr site string", R"({"config":{"hr_check":{"sites":{"btschool":{"tracker":1}}}}})", "必须是字符串"},
        {"hr site interval", R"({"config":{"hr_check":{"sites":{"btschool":{"refresh_interval":"x"}}}}})", "refresh_interval"},
        {"hr site ordering", R"({"config":{"hr_check":{"sites":{"btschool":{"refresh_interval":"1h","idle_refresh_interval":"30m"}}}}})", "须 >= refresh"},
    };
    run_cases(cases);
}

void test_trackers_and_tags() {
    std::vector<ValidationCase> cases = {
        {"trackers parent", R"({"config":{"trackers":[]}})", "trackers"},
        {"tracker item", R"({"config":{"trackers":{"x":1}}})", "必须是字典"},
        {"tracker domains missing", R"({"config":{"trackers":{"x":{}}}})", "domains"},
        {"tracker domains empty", R"({"config":{"trackers":{"x":{"domains":[]}}}})", "非空字符串列表"},
        {"tracker tags", R"({"config":{"trackers":{"x":{"domains":["a"],"tags":[1]}}}})", "第 [0] 项"},
        {"tracker speed", R"({"config":{"trackers":{"x":{"domains":["a"],"upload_speed_limit":"x"}}}})", "速度"},
        {"tracker bool", R"({"config":{"trackers":{"x":{"domains":["a"],"remove_similar_tags":"maybe"}}}})", "remove_similar_tags"},
        {"tracker rules missing", R"({"config":{"trackers":{"x":{"domains":["a"],"rules":["@missing"]}}}})", "引用的规则集不存在"},
        {"tracker rules duplicate", R"({"config":{"trackers":{"x":{"domains":["a"],"rules":["@g","@g"]}}}})", "重复"},
        {"deprecated hr check", R"({"config":{"trackers":{"x":{"domains":["a"],"hr_check":{}}}}})", "废除"},
        {"global delete tags list", R"({"config":{"delete_tags":[1]}})", "config.delete_tags[0]"},
        {"global tags list", R"({"config":{"delete_tags_if_has_no_torrents":[" "]}})", "非空字符串"},
    };
    run_cases(cases);
}

void test_rules() {
    std::vector<ValidationCase> cases = {
        {"rule group parent", R"({"config":{"default_rules":[]}})", "规则名 -> 规则spec"},
        {"rule item parent", R"({"config":{"default_rules":{"r":1}}})", "必须是字典"},
        {"rule unknown key", R"({"config":{"default_rules":{"r":{"bogus":1}}}})", "未知键"},
        {"rule bool", R"({"config":{"default_rules":{"r":{"enabled":"maybe"}}}})", "enabled"},
        {"rule interval", R"({"config":{"default_rules":{"r":{"interval":"x"}}}})", "interval"},
        {"rule cooldown zero text", R"({"config":{"default_rules":{"r":{"cooldown":"x"}}}})", "cooldown"},
        {"rule execute", R"({"config":{"default_rules":{"r":{"execute_once":"always"}}}})", "execute_once"},
        {"rule evaluation", R"({"config":{"default_rules":{"r":{"evaluation":"all2"}}}})", "evaluation"},
        {"rule trigger", R"({"config":{"default_rules":{"r":{"trigger":"never"}}}})", "trigger 取值非法"},
        {"watch trigger", R"({"config":{"default_rules":{"r":{"trigger":"interval","watch_fields":["tags"]}}}})", "仅在 trigger"},
        {"watch values", R"({"config":{"default_rules":{"r":{"trigger":"on_torrent_field_changed","watch_fields":["size"]}}}})", "watch_fields"},
        {"conditions type", R"({"config":{"default_rules":{"r":{"conditions":[]}}}})", "conditions"},
        {"empty condition", R"({"config":{"default_rules":{"r":{"conditions":{}}}}})", "条件节点必须是非空字典"},
        {"multi condition", R"({"config":{"default_rules":{"r":{"conditions":{"all":[],"any":[]}}}}})", "单键字典"},
        {"all list", R"({"config":{"default_rules":{"r":{"conditions":{"all":"x"}}}}})", "必须是列表"},
        {"expr type", R"({"config":{"default_rules":{"r":{"conditions":{"expr":1}}}}})", "expr 条件必须是字符串"},
        {"expr unknown name", R"({"config":{"default_rules":{"r":{"conditions":{"expr":"tor.bogus == 1"}}}}})", "未知取值"},
        {"unknown condition", R"({"config":{"default_rules":{"r":{"conditions":{"bogus":1}}}}})", "未知条件"},
        {"date type", R"({"config":{"default_rules":{"r":{"conditions":{"date_time":1}}}}})", "date_time"},
        {"freespace missing", R"({"config":{"default_rules":{"r":{"conditions":{"freespace":{}}}}}})", "freespace"},
        {"actions type", R"({"config":{"default_rules":{"r":{"actions":{}}}}})", "actions"},
        {"action item type", R"({"config":{"default_rules":{"r":{"actions":[1]}}}})", "必须是字典"},
        {"action missing type", R"({"config":{"default_rules":{"r":{"actions":[{"on_error":{}}]}}}})", "缺少 type"},
        {"unknown action", R"({"config":{"default_rules":{"r":{"actions":[{"type":"bogus"}]}}}})", "未知动作"},
        {"add tags", R"({"config":{"default_rules":{"r":{"actions":[{"type":"add_tags","params":1}]}}}})", "params.tags"},
        {"remove tags", R"({"config":{"default_rules":{"r":{"actions":[{"type":"remove_tags","params":42}]}}}})", "列表或字符串"},
        {"category format", R"({"config":{"default_rules":{"r":{"actions":[{"type":"add_category","params":{"format":1}}]}}}})", "format"},
        {"move path", R"({"config":{"default_rules":{"r":{"actions":[{"type":"move_to","params":{"path":1}}]}}}})", "move_to.path"},
        {"speed param", R"({"config":{"default_rules":{"r":{"actions":[{"type":"upload_speed_limit","params":[]}]}}}})", "速度字符串"},
        {"speed invalid", R"({"config":{"default_rules":{"r":{"actions":[{"type":"upload_speed_limit","params":"x"}]}}}})", "速度格式非法"},
        {"on error type", R"({"config":{"default_rules":{"r":{"actions":[{"type":"start","on_error":1}]}}}})", "必须是字典"},
        {"on error policy", R"({"config":{"default_rules":{"r":{"actions":[{"type":"start","on_error":{"policy":"x"}}]}}}})", "policy 取值非法"},
        {"on error retries", R"({"config":{"default_rules":{"r":{"actions":[{"type":"start","on_error":{"retries":"x"}}]}}}})", "retries 必须是整数"},
        {"on error backoff", R"({"config":{"default_rules":{"r":{"actions":[{"type":"start","on_error":{"backoff":0}}]}}}})", "backoff"},
        {"deleted action", R"({"config":{"default_rules":{"r":{"trigger":"on_torrent_deleted","actions":[{"type":"start"}]}}}})", "不适用于 trigger"},
    };
    run_cases(cases);
}

void test_rule_refs_and_watch_depth() {
    Json root = Json::object();
    root["config"] = Json::object();
    Json& cfg = root["config"];
    cfg["default_rules"] = Json::object();
    cfg["default_rules"]["r"] = Json::object();
    cfg["default_rules"]["r"]["conditions"] = Json::object();
    Json node = Json::object();
    node["size"] = ">1GB";
    for (int i = 0; i < 18; ++i) {
        Json next = Json::object();
        next["all"] = Json::array();
        next["all"].push_back(node);
        node = next;
    }
    cfg["default_rules"]["r"]["conditions"] = node;
    const auto errors = validate_config(root);
    CHECK(has_error(errors, "嵌套超过上限"));

    // Valid tracker rule references are accepted by aggregate validation.
    Json valid = Json::parse(R"({
      "config": {
        "trackers": {"demo": {"domains":["example.com"], "rules":["@g_rules.r"]}},
        "g_rules": {"r": {"actions":[{"type":"start"}]}}
      }
    })");
    const auto valid_errors = validate_config(valid);
    CHECK(valid_errors.empty());
    for (const auto& error : valid_errors) std::cerr << "unexpected valid error: " << error << '\n';
}

}  // namespace

int main() {
    test_top_level_and_scalars();
    test_known_sections();
    test_web_transfer();
    test_traffic_speed_and_hr_check();
    test_trackers_and_tags();
    test_rules();
    test_rule_refs_and_watch_depth();
    return auto_qb::test::finish("config_validation");
}
