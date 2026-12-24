#include "test_framework.hpp"

#include <filesystem>
#include <fstream>
#include <set>
#include <string>

#include "auto_qb/platform/fs.hpp"
#include "auto_qb/state_ledger/state.hpp"

int main(int argc, char** argv) {
    if (argc < 2) {
        std::cerr << "usage: test_state_ledger <golden-state.json>\n";
        return 2;
    }
    using auto_qb::platform::Json;
    using auto_qb::state_ledger::StateLedger;
    const auto base = std::filesystem::temp_directory_path() / "auto_qb_test_state";
    std::error_code ec;
    std::filesystem::remove_all(base, ec);
    std::filesystem::create_directories(base);

    // 1) Golden v5 fixture round-trip.
    {
        StateLedger golden(argv[1]);
        std::string error;
        CHECK(golden.load(&error));
        if (!error.empty()) std::cerr << "golden error: " << error << "\n";
        CHECK_EQ(golden.schema_version(), 5);
        CHECK(golden.data().contains("field_snapshots"));
        CHECK(golden.data().contains("transitional_missing_skips"));
    }

    // 2) Five shard key mapping + repeated save idempotency.
    const auto state_file = base / "state.json";
    const auto shard_dir = std::filesystem::path(state_file.string() + ".d");
    {
        StateLedger ledger(state_file);
        CHECK(ledger.load());
        auto& d = ledger.data();
        d["exec_history"] = Json::array({"a"});
        d["rule_traces"] = Json::object();
        d["relocate"] = Json::object();
        d["field_snapshots"] = Json::object();
        d["speed_limit_curve"] = Json::object();
        d["transitional_missing_skips"] = Json::object();
        d["some_misc_key"] = true;
        ledger.save();
        const auto rules_text = auto_qb::platform::read_text_file(shard_dir / "rules.v2.json");
        const auto torrents_text = auto_qb::platform::read_text_file(shard_dir / "torrents.v2.json");
        const auto curve_text = auto_qb::platform::read_text_file(shard_dir / "curve.v2.json");
        const auto relocate_text = auto_qb::platform::read_text_file(shard_dir / "relocate.v2.json");
        const auto misc_text = auto_qb::platform::read_text_file(shard_dir / "misc.v2.json");
        CHECK(rules_text.find("exec_history") != std::string::npos);
        CHECK(rules_text.find("rule_traces") != std::string::npos);
        CHECK(torrents_text.find("field_snapshots") != std::string::npos);
        CHECK(curve_text.find("speed_limit_curve") != std::string::npos);
        CHECK(relocate_text.find("relocate") != std::string::npos);
        CHECK(misc_text.find("transitional_missing_skips") != std::string::npos);
        CHECK(misc_text.find("some_misc_key") != std::string::npos);

        const auto manifest_before = auto_qb::platform::read_text_file(shard_dir / "manifest.json");
        ledger.save();
        CHECK_EQ(auto_qb::platform::read_text_file(shard_dir / "manifest.json"), manifest_before);
        CHECK_EQ(auto_qb::platform::read_text_file(shard_dir / "misc.v2.json"), misc_text);

        StateLedger reloaded(state_file);
        std::string error;
        CHECK(reloaded.load(&error));
        CHECK(reloaded.data() == d);
    }

    // 3) Missing shard referenced by manifest is an error, not silent erasure.
    {
        const auto copy_dir = base / "missing" / "state.json.d";
        std::filesystem::create_directories(copy_dir);
        for (const auto& entry : std::filesystem::directory_iterator(shard_dir)) {
            std::filesystem::copy_file(entry.path(), copy_dir / entry.path().filename());
        }
        std::filesystem::remove(copy_dir / "rules.v2.json");
        StateLedger ledger(base / "missing" / "state.json");
        std::string error;
        CHECK(!ledger.load(&error));
        CHECK(error.find("missing") != std::string::npos);
    }

    // 4) Corrupt manifest JSON -> error.
    {
        const auto dir = base / "corrupt" / "state.json.d";
        std::filesystem::create_directories(dir);
        {
            std::ofstream out(dir / "manifest.json", std::ios::binary);
            out << "{broken";
        }
        StateLedger ledger(base / "corrupt" / "state.json");
        std::string error;
        CHECK(!ledger.load(&error));
    }

    // 5) Illegal shard filename / path traversal rejected.
    {
        const auto dir = base / "traversal" / "state.json.d";
        std::filesystem::create_directories(dir);
        {
            std::ofstream out(dir / "manifest.json", std::ios::binary);
            out << R"({"schema_version":5,"shards":{"misc":{"file":"../evil.json"}}})";
        }
        StateLedger ledger(base / "traversal" / "state.json");
        std::string error;
        CHECK(!ledger.load(&error));
        CHECK(error.find("invalid shard") != std::string::npos);
    }

    // 6) Legacy v1-v4 single-file state migrates in memory and is written as schema 5 shards.
    {
        const auto legacy_file = base / "legacy" / "state.json";
        std::filesystem::create_directories(legacy_file.parent_path());
        {
            std::ofstream out(legacy_file, std::ios::binary);
            out << R"({"schema_version":4,"relocate":{"enabled":true},"field_snapshots":{"aaa":{}}})";
        }
        StateLedger ledger(legacy_file);
        std::string error;
        CHECK(ledger.load(&error));
        CHECK_EQ(ledger.schema_version(), 5);
        CHECK(ledger.data().contains("relocate"));
        ledger.save();
        const auto manifest = Json::parse(auto_qb::platform::read_text_file(legacy_file.string() + ".d/manifest.json"));
        CHECK_EQ(manifest.at("schema_version").get<int>(), 5);
        CHECK(auto_qb::platform::file_exists(legacy_file.string() + ".d/torrents.v2.json"));
        StateLedger reloaded(legacy_file);
        CHECK(reloaded.load());
        CHECK(reloaded.data().contains("field_snapshots"));
    }
    {
        const auto empty_file = base / "empty" / "state.json";
        StateLedger ledger(empty_file);
        CHECK(ledger.load());
        CHECK(ledger.data().empty());
        CHECK_EQ(ledger.schema_version(), 5);
    }

    // 7) Save failure surfaces as an exception.
    {
        const auto blocker = base / "blocker";
        {
            std::ofstream out(blocker, std::ios::binary);
            out << "x";
        }
        StateLedger ledger(blocker / "state.json");
        bool threw = false;
        try {
            ledger.save();
        } catch (const std::exception&) {
            threw = true;
        }
        CHECK(threw);
    }

    std::filesystem::remove_all(base, ec);
    return auto_qb::test::finish("state_ledger");
}