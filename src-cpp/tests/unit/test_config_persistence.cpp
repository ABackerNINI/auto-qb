#include "test_framework.hpp"

#include <filesystem>
#include <fstream>
#include <string>

#include "auto_qb/config_runtime/config_persistence.hpp"
#include "auto_qb/platform/fs.hpp"

int main() {
    using auto_qb::config_runtime::ConfigWriteResult;
    using auto_qb::config_runtime::config_backup_path;
    using auto_qb::config_runtime::merge_config_documents;
    using auto_qb::config_runtime::restore_masked_values;
    using auto_qb::config_runtime::write_config_document;
    using auto_qb::platform::Json;

    const auto_qb::test::ScopedTempDir base("auto_qb_config_persistence_coverage");

    // Deep merge: nested objects merge, arrays/scalars replace, null deletes.
    Json old = Json::parse(R"({
      "keep": "old",
      "remove": 9,
      "arr": [1, 2],
      "nested": {"a": 1, "z": 0}
    })");
    Json overlay = Json::parse(R"({
      "nested": {"a": 2, "b": true},
      "arr": [3],
      "remove": null,
      "new": "value"
    })");
    Json merged = merge_config_documents(old, overlay);
    CHECK_EQ(merged.at("keep").get<std::string>(), std::string("old"));
    CHECK_EQ(merged.at("new").get<std::string>(), std::string("value"));
    CHECK_EQ(merged.at("nested").at("a").get<int>(), 2);
    CHECK(merged.at("nested").at("b").get<bool>());
    CHECK_EQ(merged.at("nested").at("z").get<int>(), 0);
    CHECK_EQ(merged.at("arr").size(), 1U);
    CHECK_EQ(merged.at("arr")[0].get<int>(), 3);
    CHECK(!merged.contains("remove"));

    CHECK(merge_config_documents(old, Json(nullptr)).is_null());
    Json scalar_overlay = Json::parse(R"([1])");
    CHECK(merge_config_documents(old, scalar_overlay).is_array());
    Json nonobject_base = Json::parse(R"([1])");
    CHECK_EQ(merge_config_documents(nonobject_base, overlay).dump(), overlay.dump());

    // Sensitive scalar and URL userinfo restoration.
    Json secrets_old = Json::parse(R"({
      "password": "super-secret",
      "qb": {"url": "http://qb-user:qb-pass@127.0.0.1:8080/qb"},
      "web": {"transfer": {"targets": [
        {"name": "alpha", "type": "qbittorrent", "base_url": "http://tr-user:tr-pass@transfer.example:9090/api"}
      ]}}
    })");
    Json secrets_new = Json::parse(R"({
      "password": "********",
      "qb": {"url": "http://qb-user:***@127.0.0.1:8080/qb"},
      "web": {"transfer": {"targets": [
        {"name": "alpha", "type": "qbittorrent", "base_url": "http://tr-user:***@transfer.example:9090/api"}
      ]}}
    })");
    auto restored = restore_masked_values(secrets_new, secrets_old);
    CHECK(restored.ok);
    CHECK(restored.missing.empty());
    CHECK_EQ(secrets_new.at("password").get<std::string>(), std::string("super-secret"));
    CHECK_EQ(secrets_new.at("qb").at("url").get<std::string>(),
             std::string("http://qb-user:qb-pass@127.0.0.1:8080/qb"));
    CHECK_EQ(secrets_new.at("web").at("transfer").at("targets")[0].at("base_url").get<std::string>(),
             std::string("http://tr-user:tr-pass@transfer.example:9090/api"));

    // Missing old scalar and mismatched URL identity are explicit failures.
    Json missing_new = Json::parse(R"({"password":"********","url":"http://u:***@host:1/p"})");
    Json missing_old = Json::parse(R"({"other":"x","url":"http://u:old@other:2/p"})");
    auto missing_result = restore_masked_values(missing_new, missing_old);
    CHECK(!missing_result.ok);
    CHECK(missing_result.missing.size() >= 2U);

    // Non-array old value has no stable positional credential pairing.
    Json bad_array_new = Json::parse(R"({"items":[{"password":"********"}]})");
    Json bad_array_old = Json::parse(R"({"items":{"password":"secret"}})");
    auto bad_array_result = restore_masked_values(bad_array_new, bad_array_old);
    CHECK(!bad_array_result.ok);
    CHECK(!bad_array_result.missing.empty());

    // Unmatched transfer target with a changed endpoint cannot borrow another credential.
    Json transfer_new = Json::parse(R"({
      "web": {"transfer": {"targets": [
        {"name": "alpha", "type": "qbittorrent", "base_url": "http://u:***@same.example:1/api"},
        {"name": "beta", "type": "qbittorrent", "base_url": "http://u:***@changed.example:2/api"}
      ]}}
    })");
    Json transfer_old = Json::parse(R"({
      "web": {"transfer": {"targets": [
        {"name": "alpha", "type": "qbittorrent", "base_url": "http://u:secret@same.example:1/api"},
        {"name": "beta", "type": "qbittorrent", "base_url": "http://u:secret@old.example:3/api"}
      ]}}
    })");
    auto transfer_result = restore_masked_values(transfer_new, transfer_old);
    CHECK(!transfer_result.ok);
    bool changed_target_reported = false;
    for (const auto& item : transfer_result.missing) {
        if (item.find("targets[1]") != std::string::npos) changed_target_reported = true;
    }
    CHECK(changed_target_reported);

    // F28: no-userinfo URL path/query mask restoration and its negative guards.
    const std::string masked_url =
        "https://host.example:8443/api/***/items?token=***&mode=readonly";
    const std::string real_url =
        "https://host.example:8443/api/secret-seg/items?token=abc123&mode=readonly";
    auto check_url_restore = [&](const std::string& old_url, bool expect_ok) {
        Json cur = Json::parse(R"({"url":")" + masked_url + R"("})");
        Json old = Json::parse(R"({"url":")" + old_url + R"("})");
        auto res = restore_masked_values(cur, old);
        CHECK_EQ(res.ok, expect_ok);
        if (expect_ok) {
            CHECK(res.missing.empty());
            CHECK_EQ(cur.at("url").get<std::string>(), real_url);
        } else {
            CHECK(!res.missing.empty());
            CHECK(res.missing[0].find("(masked-url-path/query)") != std::string::npos);
        }
    };
    check_url_restore(real_url, true);
    check_url_restore("https://other.example:8443/api/secret-seg/items?token=abc123&mode=readonly", false);
    check_url_restore("https://host.example:8443/api/secret-seg/other?token=abc123&mode=readonly", false);
    check_url_restore("https://host.example:8443/api/secret-seg/items", false);
    check_url_restore("https://host.example:8443/api/***/items?token=abc123&mode=readonly", false);

    // Backup path honors explicit data directory.
    const auto backup = config_backup_path((base / "config.yml").string(),
                                           (base / "data").string());
    CHECK(backup.find((base / "data").string()) != std::string::npos);
    CHECK(backup.find("config.yml.bak") != std::string::npos);

    // Successful first write creates no backup; second valid write backs up old bytes.
    const auto data_dir = base / "data";
    std::filesystem::create_directories(data_dir);
    const auto config_path = base / "config.yml";
    // Double-quoted YAML treats backslashes as escape sequences (e.g. \U in
    // C:\Users\...), so embed generic paths with forward slashes instead.
    const std::string valid_yaml =
        "config:\n"
        "  data_dir: \"" + data_dir.generic_string() + "\"\n"
        "  state_file: \"" + (data_dir / "state.json").generic_string() + "\"\n"
        "  qbittorrent:\n"
        "    host: 127.0.0.1\n"
        "    port: 8080\n";
    Json valid_tree = auto_qb::platform::parse_yaml_string(valid_yaml);
    ConfigWriteResult first = write_config_document(config_path.string(),
                                                    data_dir.string(), valid_tree);
    CHECK(first.ok);
    CHECK(first.error.empty());
    CHECK(!first.backup_created);
    CHECK(std::filesystem::exists(config_path));
    CHECK(first.reloaded.config != nullptr);
    CHECK(first.reloaded.errors.empty());

    Json second_tree = valid_tree;
    second_tree["config"]["main_tick"] = "2S";
    ConfigWriteResult second = write_config_document(config_path.string(),
                                                     data_dir.string(), second_tree);
    CHECK(second.ok);
    CHECK(second.backup_created);
    CHECK(std::filesystem::exists(second.backup_path));
    CHECK(second.reloaded.config != nullptr);

    // Validation failure happens before replacing an existing file.
    const std::string before_invalid =
        auto_qb::platform::read_text_file(config_path);
    Json invalid_tree = Json::parse(R"({"config":{"main_tick":0.1}})");
    ConfigWriteResult invalid = write_config_document(config_path.string(),
                                                      data_dir.string(), invalid_tree);
    CHECK(!invalid.ok);
    CHECK_EQ(invalid.error_code, std::string("config_validation_failed"));
    CHECK(invalid.http_status == 400);
    CHECK_EQ(auto_qb::platform::read_text_file(config_path), before_invalid);

    // Empty path has an explicit machine-readable result.
    ConfigWriteResult empty_path = write_config_document("", data_dir.string(), valid_tree);
    CHECK(!empty_path.ok);
    CHECK_EQ(empty_path.error_code, std::string("config_path_missing"));
    CHECK(empty_path.http_status == 500);

    // Writing through an existing directory reaches the generic write-failure path.
    const auto directory_path = base / "existing_directory";
    std::filesystem::create_directories(directory_path);
    ConfigWriteResult write_io_failure =
        write_config_document(directory_path.string(), data_dir.string(), valid_tree);
    CHECK(!write_io_failure.ok);
    CHECK_EQ(write_io_failure.error_code, std::string("config_write_failed"));
    CHECK(write_io_failure.http_status == 500);

    return auto_qb::test::failures() == 0 ? 0 : 1;
}
