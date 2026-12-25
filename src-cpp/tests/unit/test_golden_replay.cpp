#include "test_framework.hpp"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cctype>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <httplib.h>
#include <iomanip>
#include <map>
#include <mutex>
#include <nlohmann/json.hpp>
#include <openssl/evp.h>
#include <set>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/write_actions/write_actions.hpp"

namespace {

using Json = nlohmann::ordered_json;

std::string read_file(const std::filesystem::path& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) throw std::runtime_error("cannot read " + path.string());
    std::ostringstream buffer;
    buffer << in.rdbuf();
    return buffer.str();
}

struct RecordedRequest {
    std::string method;
    std::string path;
    std::string query;
    std::map<std::string, std::string> form;
};

std::string fixture_response(const std::filesystem::path& golden, const std::string& scenario) {
    static const std::map<std::string, std::string> kFiles = {
        {"add_tags", "sync_incremental_add_tags.json"},     {"set_category", "sync_incremental_set_category.json"},
        {"pause", "sync_incremental_pause.json"},           {"resume", "sync_incremental_resume.json"},
        {"delete", "sync_incremental_delete.json"},
    };
    const auto it = kFiles.find(scenario);
    if (it == kFiles.end()) throw std::runtime_error("unknown scenario " + scenario);
    const Json wrapper = Json::parse(read_file(golden / "qB" / it->second));
    return wrapper.at("response").dump();
}

std::string sha256_file(const std::filesystem::path& path) {
    std::ifstream input(path, std::ios::binary);
    if (!input) throw std::runtime_error("cannot hash " + path.string());
    EVP_MD_CTX* context = EVP_MD_CTX_new();
    if (!context) throw std::runtime_error("cannot create SHA-256 context");
    try {
        if (EVP_DigestInit_ex(context, EVP_sha256(), nullptr) != 1)
            throw std::runtime_error("SHA-256 init failed");
        char buffer[4096];
        while (input) {
            input.read(buffer, sizeof(buffer));
            const auto count = static_cast<std::size_t>(input.gcount());
            if (count && EVP_DigestUpdate(context, buffer, count) != 1)
                throw std::runtime_error("SHA-256 update failed");
        }
        unsigned char digest[EVP_MAX_MD_SIZE]{};
        unsigned int length = 0;
        if (EVP_DigestFinal_ex(context, digest, &length) != 1)
            throw std::runtime_error("SHA-256 final failed");
        std::ostringstream out;
        out << std::hex << std::setfill('0');
        for (unsigned int i = 0; i < length; ++i)
            out << std::setw(2) << static_cast<unsigned>(digest[i]);
        EVP_MD_CTX_free(context);
        return out.str();
    } catch (...) {
        EVP_MD_CTX_free(context);
        throw;
    }
}

bool is_safe_manifest_path(const std::string& value) {
    if (value.empty() || value.front() == '/' || value.front() == '\\') return false;
    if (value.find('\\') != std::string::npos || value.find("..") != std::string::npos) return false;
    if (value.size() >= 2 && std::isalpha(static_cast<unsigned char>(value[0])) && value[1] == ':')
        return false;
    return true;
}

std::string compact_json(const Json& value) {
    const auto text = value.dump();
    return text.size() > 180 ? text.substr(0, 177) + "..." : text;
}

struct JsonDiffOptions {
    double absolute_epsilon = 1e-9;
    double relative_epsilon = 1e-9;
    std::set<std::string> normalize_exact_paths;
};

void collect_json_diffs(const Json& expected, const Json& actual, const std::string& path,
                        const JsonDiffOptions& options, std::vector<std::string>& errors) {
    const bool exact_normalized_path = options.normalize_exact_paths.contains(path);
    const bool matching_objects = expected.is_object() && actual.is_object();
    const bool matching_arrays = expected.is_array() && actual.is_array();

    // Exact-path normalization applies to the scalar node itself. A matching
    // object/array still recurses so "/ts" does not swallow "/ts/child".
    if (exact_normalized_path && !matching_objects && !matching_arrays) return;

    if (expected.is_object() || actual.is_object()) {
        if (!expected.is_object() || !actual.is_object()) {
            if (!exact_normalized_path) {
                errors.push_back(path + ": type mismatch expected=" + compact_json(expected) +
                                 " actual=" + compact_json(actual));
            }
            return;
        }
        std::set<std::string> keys;
        for (auto it = expected.begin(); it != expected.end(); ++it) keys.insert(it.key());
        for (auto it = actual.begin(); it != actual.end(); ++it) keys.insert(it.key());
        for (const auto& key : keys) {
            const std::string child = path + "/" + key;
            if (!expected.contains(key)) {
                errors.push_back(child + ": unexpected actual field " + compact_json(actual.at(key)));
            } else if (!actual.contains(key)) {
                errors.push_back(child + ": missing expected field " + compact_json(expected.at(key)));
            } else {
                collect_json_diffs(expected.at(key), actual.at(key), child, options, errors);
            }
        }
        return;
    }

    if (expected.is_array() || actual.is_array()) {
        if (!expected.is_array() || !actual.is_array()) {
            errors.push_back(path + ": array/value mismatch expected=" + compact_json(expected) +
                             " actual=" + compact_json(actual));
            return;
        }
        if (expected.size() != actual.size()) {
            errors.push_back(path + ": array length expected=" + std::to_string(expected.size()) +
                             " actual=" + std::to_string(actual.size()));
        }
        for (std::size_t i = 0; i < std::min(expected.size(), actual.size()); ++i)
            collect_json_diffs(expected[i], actual[i], path + "/" + std::to_string(i),
                              options, errors);
        return;
    }

    if (expected.is_number() && actual.is_number()) {
        if (expected.is_number_integer() && actual.is_number_integer()) {
            if (expected.get<long long>() != actual.get<long long>())
                errors.push_back(path + ": integer expected=" + compact_json(expected) +
                                 " actual=" + compact_json(actual));
            return;
        }
        const double a = expected.get<double>();
        const double b = actual.get<double>();
        const double tolerance = options.absolute_epsilon +
                                 options.relative_epsilon * std::max({1.0, std::abs(a), std::abs(b)});
        if (std::abs(a - b) > tolerance)
            errors.push_back(path + ": number expected=" + compact_json(expected) +
                             " actual=" + compact_json(actual) + " tolerance=" +
                             std::to_string(tolerance));
        return;
    }

    if (expected != actual)
        errors.push_back(path + ": expected=" + compact_json(expected) +
                         " actual=" + compact_json(actual));
}

struct JsonDiffCase {
    std::string name;
    std::string expected;
    std::string actual;
    JsonDiffOptions options;
    std::vector<std::string> needles;
    bool expect_differences = true;
};

void run_json_diff_case(const JsonDiffCase& item) {
    Json expected;
    Json actual;
    try {
        expected = Json::parse(item.expected);
        actual = Json::parse(item.actual);
    } catch (const std::exception& error) {
        std::cerr << "[golden-diff] invalid case JSON " << item.name << ": " << error.what() << '\n';
        CHECK(false);
        return;
    }
    std::vector<std::string> errors;
    collect_json_diffs(expected, actual, "", item.options, errors);
    if (!item.expect_differences) {
        CHECK(errors.empty());
        for (const auto& error : errors)
            std::cerr << "[golden-diff] unexpected diff for " << item.name << ": " << error << '\n';
        return;
    }
    CHECK(!errors.empty());
    for (const auto& needle : item.needles) {
        bool found = false;
        for (const auto& error : errors) {
            if (error.find(needle) != std::string::npos) {
                found = true;
                break;
            }
        }
        if (!found) {
            std::cerr << "[golden-diff] " << item.name << " missing needle: " << needle << '\n';
            for (const auto& error : errors) std::cerr << "  " << error << '\n';
            CHECK(false);
        }
    }
}

void verify_json_diff_table() {
    JsonDiffOptions exact_ts;
    exact_ts.normalize_exact_paths.insert("/ts");
    JsonDiffOptions one_absolute_tolerance;
    one_absolute_tolerance.absolute_epsilon = 1.0;
    one_absolute_tolerance.relative_epsilon = 0.0;

    const std::vector<JsonDiffCase> cases = {
        {"object/array type", R"({"x":{"a":1}})", R"({"x":[1]})", {}, {"/x: type mismatch"}},
        {"array/object type", R"({"x":[1]})", R"({"x":{"a":1}})", {}, {"/x: type mismatch"}},
        {"array length", R"({"x":[1,2]})", R"({"x":[1,2,3]})", {}, {"/x: array length expected=2 actual=3"}},
        {"array length with shared prefix", R"({"x":[1,2]})", R"({"x":[1,9]})", {}, {"/x/1: integer"}},
        {"null versus string", R"({"x":null})", R"({"x":"null"})", {}, {"/x: expected=null actual=\"null\""}},
        {"string versus number", R"({"x":"1"})", R"({"x":1})", {}, {"/x: expected=\"1\" actual=1"}},
        {"nested path", R"({"ts":{"child":1}})", R"({"ts":{"child":2}})", {}, {"/ts/child: integer"}},
        {"exact root path does not normalize child",
         R"({"ts":{"child":1}})", R"({"ts":{"child":2}})", exact_ts, {"/ts/child: integer"}},
        {"exact scalar path is normalized",
         R"({"ts":"a"})", R"({"ts":"b"})", exact_ts, {}, false},
        {"inclusive absolute tolerance",
         R"({"x":1.0})", R"({"x":2.0})", one_absolute_tolerance, {}, false},
        {"outside absolute tolerance",
         R"({"x":1.0})", R"({"x":2.0000000001})", one_absolute_tolerance, {"/x: number"}},
        {"relative tolerance is applied",
         R"({"x":1e12})", R"({"x":1000000000001.0})", {}, {}, false},
        {"relative tolerance failure",
         R"({"x":1e12})", R"({"x":1000000002000.0})", {}, {"/x: number"}},
        {"missing nested field", R"({"a":{"b":1}})", R"({"a":{}})", {}, {"/a/b: missing expected field"}},
        {"unexpected nested field", R"({"a":{}})", R"({"a":{"b":1}})", {}, {"/a/b: unexpected actual field"}},
    };
    for (const auto& item : cases) run_json_diff_case(item);
}

void verify_deterministic_json_diff() {
    verify_json_diff_table();
    Json order_a = Json::parse(R"({"b":[1,2],"a":{"x":1.0000000001},"ts":"2026-01-01T00:00:00Z"})");
    Json order_b = Json::parse(R"({"a":{"x":1.0},"ts":"runtime","b":[1,2]})");
    JsonDiffOptions options;
    options.normalize_exact_paths.insert("/ts");
    std::vector<std::string> errors;
    collect_json_diffs(order_a, order_b, "", options, errors);
    CHECK(errors.empty());
    for (const auto& error : errors) std::cerr << "[golden-diff] " << error << '\n';

    Json changed = Json::parse(R"({"a":{"x":1.5},"ts":"runtime","b":[1,2]})");
    std::vector<std::string> real_diffs;
    collect_json_diffs(order_a, changed, "", options, real_diffs);
    CHECK_EQ(real_diffs.size(), static_cast<std::size_t>(1));
    CHECK(real_diffs.front().find("/a/x") != std::string::npos);

    Json reordered_array = Json::parse(R"({"b":[2,1]})");
    std::vector<std::string> array_diffs;
    collect_json_diffs(Json::parse(R"({"b":[1,2]})"), reordered_array, "", {}, array_diffs);
    CHECK(!array_diffs.empty());
}

std::vector<std::string> collect_golden_contract_errors(
    const std::filesystem::path& golden) {
    std::vector<std::string> errors;
    const auto manifest_path = golden / "manifest.json";
    if (!std::filesystem::is_regular_file(manifest_path)) {
        errors.push_back("missing manifest.json: " + manifest_path.string());
        return errors;
    }

    Json manifest;
    try {
        manifest = Json::parse(read_file(manifest_path));
    } catch (const std::exception& error) {
        errors.push_back("invalid JSON manifest.json: " + std::string(error.what()));
        return errors;
    }

    const std::set<std::string> intentionally_unhashed = {
        "README.md",
        "manifest.json",
        "state/files/state.json.d/manifest.json",
    };
    std::set<std::string> declared;
    std::set<std::string> actual_files;
    for (const auto& entry : std::filesystem::recursive_directory_iterator(golden)) {
        if (!entry.is_regular_file()) continue;
        std::string relative = std::filesystem::relative(entry.path(), golden).generic_string();
        actual_files.insert(relative);
    }

    if (!manifest.contains("files") || !manifest["files"].is_array()) {
        errors.emplace_back("manifest.files must be an array");
    } else {
        const auto& entries = manifest["files"];
        if (manifest.value("file_count", -1) != static_cast<int>(entries.size()))
            errors.push_back("manifest.file_count does not match files length");
        for (const auto& item : entries) {
            if (!item.is_object() || !item.contains("path") || !item["path"].is_string()) {
                errors.push_back("manifest entry is missing a string path");
                continue;
            }
            const std::string relative = item["path"].get<std::string>();
            if (!is_safe_manifest_path(relative)) {
                errors.push_back("unsafe manifest path: " + relative);
                continue;
            }
            if (!declared.insert(relative).second)
                errors.push_back("duplicate manifest path: " + relative);
            const auto path = golden / relative;
            if (!std::filesystem::is_regular_file(path)) {
                errors.push_back("manifest fixture missing: " + relative);
                continue;
            }
            if (item.value("size_bytes", -1LL) !=
                static_cast<long long>(std::filesystem::file_size(path)))
                errors.push_back("size mismatch: " + relative);
            const std::string actual_hash = sha256_file(path);
            if (!item.contains("sha256") || !item["sha256"].is_string() ||
                item["sha256"].get<std::string>() != actual_hash)
                errors.push_back("sha256 mismatch: " + relative);
        }
    }

    for (const auto& relative : actual_files) {
        if (!declared.contains(relative) && !intentionally_unhashed.contains(relative))
            errors.push_back("file absent from manifest and not whitelisted: " + relative);
    }
    for (const auto& relative : declared) {
        if (!actual_files.contains(relative)) errors.push_back("declared file absent: " + relative);
    }

    for (const auto& relative : actual_files) {
        if (relative.size() >= 5 && relative.compare(relative.size() - 5, 5, ".json") == 0) {
            try {
                Json parsed_json = Json::parse(read_file(golden / relative));
                (void)parsed_json;
            } catch (const std::exception& error) {
                errors.push_back("invalid JSON " + relative + ": " + error.what());
            }
        }
    }

    Json meta;
    try {
        meta = Json::parse(read_file(golden / "meta.json"));
    } catch (const std::exception& error) {
        errors.push_back(std::string("meta.json invalid JSON: ") + error.what());
    }
    if (!meta.is_object()) {
        errors.push_back("meta.json root must be an object");
    } else {
        const auto is_sha1 = [](const std::string& value) {
            return value.size() == 40 && std::all_of(value.begin(), value.end(), [](char ch) {
                return (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f');
            });
        };
        if (meta.value("normalization_version", std::string{}) != "2")
            errors.push_back("meta.json normalization_version must be string \"2\"");
        if (!is_sha1(meta.value("git_head", std::string{})))
            errors.push_back("meta.json git_head must be a 40-char lowercase SHA-1");
        // git_head 是夹具录制时的历史源码版本, 不与当前工作树 HEAD 比较。
        const std::vector<std::string> expected_state_files = {
            "state/files/state.json.d/curve.v2.json",
            "state/files/state.json.d/manifest.json",
            "state/files/state.json.d/misc.v2.json",
            "state/files/state.json.d/relocate.v2.json",
            "state/files/state.json.d/rules.v2.json",
            "state/files/state.json.d/torrents.v2.json",
        };
        if (!meta.contains("state_files") || !meta["state_files"].is_array() ||
            meta["state_files"].size() != expected_state_files.size()) {
            errors.push_back("meta.json state_files must list exactly six state shard files");
        } else {
            for (std::size_t i = 0; i < expected_state_files.size(); ++i) {
                const auto& item = meta["state_files"][i];
                if (!item.is_string() || item.get<std::string>() != expected_state_files[i])
                    errors.push_back("meta.json state_files[" + std::to_string(i) +
                                     "] expected " + expected_state_files[i]);
            }
        }
        if (!meta.contains("seeds") || !meta["seeds"].is_array() || meta["seeds"].size() != 3) {
            errors.push_back("meta.json seeds must contain exactly three fixtures");
        } else {
            for (std::size_t i = 0; i < meta["seeds"].size(); ++i) {
                const auto& seed = meta["seeds"][i];
                if (!seed.is_object() || !seed.contains("key") || !seed["key"].is_string() ||
                    !seed.contains("hash") || !seed["hash"].is_string() ||
                    !is_sha1(seed.value("hash", std::string{}))) {
                    errors.push_back("meta.json seeds[" + std::to_string(i) +
                                     "] must have string key and SHA-1 hash");
                }
            }
        }
    }

    Json coverage = Json::object();
    try {
        coverage = Json::parse(read_file(golden / "coverage.json"));
    } catch (const std::exception& error) {
        errors.push_back("invalid JSON coverage.json: " + std::string(error.what()));
    }
    if (!coverage.is_array() || coverage.size() != 18)
        errors.push_back("coverage.json must contain 18 ordered matrix rows");
    else {
        std::set<std::string> items;
        for (std::size_t i = 0; i < coverage.size(); ++i) {
            const auto& row = coverage[i];
            if (!row.is_object() || !row.contains("item") || !row["item"].is_string())
                errors.push_back("coverage row " + std::to_string(i) + " has invalid item");
            else items.insert(row["item"].get<std::string>());
            if (row.contains("present") && !row["present"].is_boolean())
                errors.push_back("coverage present must be boolean at row " + std::to_string(i));
            if (row.contains("files") && row["files"].is_array()) {
                for (const auto& file : row["files"]) {
                    if (!file.is_string()) continue;
                    const std::string pattern = file.get<std::string>();
                    if (pattern.find('*') == std::string::npos &&
                        !std::filesystem::exists(golden / pattern))
                        errors.push_back("coverage fixture missing: " + pattern);
                }
            }
        }
        if (items.size() != coverage.size()) errors.push_back("coverage item names are not unique");
    }

    Json writes = Json::object();
    try {
        writes = Json::parse(read_file(golden / "qB" / "write_sequence.json"));
    } catch (const std::exception& error) {
        errors.push_back("invalid JSON qB/write_sequence.json: " + std::string(error.what()));
    }
    const std::vector<std::string> expected_paths = {
        "/api/v2/torrents/addTags", "/api/v2/torrents/setCategory",
        "/api/v2/torrents/stop", "/api/v2/torrents/start",
        "/api/v2/torrents/delete",
    };
    if (!writes.is_array() || writes.size() != expected_paths.size())
        errors.push_back("write_sequence.json must contain exactly 5 ordered requests");
    else {
        for (std::size_t i = 0; i < expected_paths.size(); ++i) {
            const auto& request = writes[i];
            if (!request.is_object() || request.value("method", "") != "POST" ||
                request.value("path", "") != expected_paths[i])
                errors.push_back("write sequence order/method mismatch at " + std::to_string(i));
        }
        const auto& delete_request = writes.back();
        if (!delete_request.contains("form") ||
            delete_request["form"].value("deleteFiles", "") != "True")
            errors.push_back("final delete request must record deleteFiles=True");
    }

    Json state_manifest = Json::object();
    try {
        state_manifest = Json::parse(
            read_file(golden / "state" / "files" / "state.json.d" / "manifest.json"));
    } catch (const std::exception& error) {
        errors.push_back("invalid JSON state shard manifest: " + std::string(error.what()));
    }
    Json reconstructed_state = Json::object();
    bool state_shards_complete = true;
    const std::size_t errors_before_shards = errors.size();
    if (!state_manifest.is_object() || !state_manifest.contains("shards") ||
        !state_manifest["shards"].is_object()) {
        errors.push_back("runtime state manifest must contain shards object");
        state_shards_complete = false;
    }
    else {
        for (auto it = state_manifest["shards"].begin(); it != state_manifest["shards"].end(); ++it) {
            const auto& shard = it.value();
            if (!shard.is_object() || !shard.contains("file") || !shard["file"].is_string()) {
                errors.push_back("invalid state shard entry: " + it.key());
                continue;
            }
            const std::string file = shard["file"].get<std::string>();
            if (!is_safe_manifest_path(file)) {
                errors.push_back("unsafe state shard filename: " + file);
                continue;
            }
            const auto path = golden / "state" / "files" / "state.json.d" / file;
            if (!std::filesystem::is_regular_file(path))
                errors.push_back("state shard missing: " + file);
            else {
                try {
                    const Json parsed = Json::parse(read_file(path));
                    if (!parsed.is_object()) {
                        errors.push_back("state shard is not object: " + file);
                    } else {
                        for (auto kv = parsed.begin(); kv != parsed.end(); ++kv)
                            reconstructed_state[kv.key()] = kv.value();
                    }
                } catch (const std::exception& error) {
                    errors.push_back("invalid state shard JSON " + file + ": " + error.what());
                }
            }
        }
    }
    state_shards_complete = errors.size() == errors_before_shards;

    Json merged = Json::object();
    try {
        merged = Json::parse(read_file(golden / "state" / "merged_state.json"));
    } catch (const std::exception& error) {
        errors.push_back("invalid JSON state/merged_state.json: " + std::string(error.what()));
    }
    if (!merged.is_object() || merged.value("schema_version", 0) != 5 ||
        !merged.contains("transitional_missing_skips")) {
        errors.push_back("merged_state.json must be schema 5 with skip ledger");
    } else if (state_shards_complete) {
        Json expected_state = merged;
        expected_state.erase("schema_version");
        std::vector<std::string> state_diffs;
        JsonDiffOptions state_options;
        collect_json_diffs(expected_state, reconstructed_state, "",
                           state_options, state_diffs);
        for (const auto& diff : state_diffs)
            errors.push_back("merged state does not match shard reconstruction: " + diff);
    }

    return errors;
}

void verify_static_golden_contract(const std::filesystem::path& golden) {
    const auto errors = collect_golden_contract_errors(golden);
    for (const auto& error : errors) std::cerr << "[golden-contract] " << error << '\n';
    CHECK(errors.empty());
}

bool has_golden_error(const std::vector<std::string>& errors, const std::string& needle) {
    for (const auto& error : errors) {
        if (error.find(needle) != std::string::npos) return true;
    }
    return false;
}

struct GoldenNegativeFixture {
    std::filesystem::path root;

    explicit GoldenNegativeFixture(const std::filesystem::path& source) {
        root = std::filesystem::temp_directory_path() /
               ("auto-qb-golden-negative-" + std::to_string(reinterpret_cast<std::uintptr_t>(this)));
        std::error_code error;
        std::filesystem::remove_all(root, error);
        std::filesystem::create_directories(root, error);
        std::filesystem::copy(source, root,
                              std::filesystem::copy_options::recursive |
                                  std::filesystem::copy_options::overwrite_existing,
                              error);
        if (error) throw std::runtime_error("cannot copy golden fixture: " + error.message());
    }

    GoldenNegativeFixture(const GoldenNegativeFixture&) = delete;
    GoldenNegativeFixture& operator=(const GoldenNegativeFixture&) = delete;

    ~GoldenNegativeFixture() {
        std::error_code error;
        std::filesystem::remove_all(root, error);
    }

    void write(const std::string& relative, const std::string& content) const {
        const auto path = root / relative;
        std::ofstream out(path, std::ios::binary | std::ios::trunc);
        if (!out) throw std::runtime_error("cannot write " + path.string());
        out << content;
        if (!out) throw std::runtime_error("failed writing " + path.string());
    }

    Json read_json(const std::string& relative) const {
        return Json::parse(read_file(root / relative));
    }

    void write_json(const std::string& relative, const Json& value) const {
        write(relative, value.dump(2));
    }

    Json manifest_entry(const std::string& relative) const {
        auto manifest = read_json("manifest.json");
        for (auto& entry : manifest["files"]) {
            if (entry.value("path", std::string{}) == relative) return entry;
        }
        throw std::runtime_error("manifest entry not found: " + relative);
    }

    void update_manifest_entry(const std::string& relative, const Json& updated) const {
        auto manifest = read_json("manifest.json");
        for (auto& entry : manifest["files"]) {
            if (entry.value("path", std::string{}) == relative) {
                entry = updated;
                write_json("manifest.json", manifest);
                return;
            }
        }
        throw std::runtime_error("manifest entry not found: " + relative);
    }

    std::vector<std::string> errors() const {
        return collect_golden_contract_errors(root);
    }
};

void verify_negative_golden_mutations(const std::filesystem::path& golden) {
    const std::string torrent_file = "qB/sync_full.json";

    {
        GoldenNegativeFixture fixture(golden);
        auto entry = fixture.manifest_entry(torrent_file);
        entry["sha256"] = "0000000000000000000000000000000000000000";
        fixture.update_manifest_entry(torrent_file, entry);
        const auto errors = fixture.errors();
        CHECK(has_golden_error(errors, "sha256 mismatch: " + torrent_file));
    }

    {
        GoldenNegativeFixture fixture(golden);
        const auto path = fixture.root / torrent_file;
        const auto old_size = std::filesystem::file_size(path);
        {
            std::ofstream out(path, std::ios::binary | std::ios::app);
            out << '\n';
        }
        auto entry = fixture.manifest_entry(torrent_file);
        entry["size_bytes"] = static_cast<long long>(old_size);
        entry["sha256"] = sha256_file(path);
        fixture.update_manifest_entry(torrent_file, entry);
        const auto errors = fixture.errors();
        CHECK(has_golden_error(errors, "size mismatch: " + torrent_file));
        CHECK(!has_golden_error(errors, "sha256 mismatch: " + torrent_file));
    }

    {
        GoldenNegativeFixture fixture(golden);
        auto manifest = fixture.read_json("manifest.json");
        manifest["files"].push_back(manifest["files"].front());
        manifest["file_count"] = static_cast<int>(manifest["files"].size());
        fixture.write_json("manifest.json", manifest);
        const auto errors = fixture.errors();
        CHECK(has_golden_error(errors, "duplicate manifest path"));
    }

    {
        GoldenNegativeFixture fixture(golden);
        auto manifest = fixture.read_json("manifest.json");
        manifest["files"].front()["path"] = "../escape.json";
        fixture.write_json("manifest.json", manifest);
        const auto errors = fixture.errors();
        CHECK(has_golden_error(errors, "unsafe manifest path: ../escape.json"));
    }

    {
        GoldenNegativeFixture fixture(golden);
        fixture.write("coverage.json", "{not valid json");
        const auto errors = fixture.errors();
        CHECK(has_golden_error(errors, "invalid JSON coverage.json"));
    }

    {
        GoldenNegativeFixture fixture(golden);
        std::filesystem::remove(
            fixture.root / "state/files/state.json.d/rules.v2.json");
        const auto errors = fixture.errors();
        CHECK(has_golden_error(errors, "state shard missing: rules.v2.json"));
    }

    {
        GoldenNegativeFixture fixture(golden);
        auto merged = fixture.read_json("state/merged_state.json");
        merged["schema_version"] = 4;
        fixture.write_json("state/merged_state.json", merged);
        const auto errors = fixture.errors();
        CHECK(has_golden_error(errors, "merged_state.json must be schema 5"));
    }

    {
        GoldenNegativeFixture fixture(golden);
        auto writes = fixture.read_json("qB/write_sequence.json");
        const std::string first = writes[0]["path"];
        writes[0]["path"] = writes[1]["path"];
        writes[1]["path"] = first;
        fixture.write_json("qB/write_sequence.json", writes);
        const auto errors = fixture.errors();
        CHECK(has_golden_error(errors, "write sequence order/method mismatch at 0"));
    }
}

}  // namespace

int main(int argc, char** argv) {
    CHECK(argc >= 2);
    const std::filesystem::path golden = argv[1];
    verify_deterministic_json_diff();
    verify_negative_golden_mutations(golden);
    verify_static_golden_contract(golden);
    if (auto_qb::test::failures() != 0) return 1;
    const std::string full_json = read_file(golden / "qB" / "sync_full.json");
    const std::string files_alpha = read_file(golden / "qB" / "files_alpha.json");
    const std::string files_beta = read_file(golden / "qB" / "files_beta.json");
    const std::string trackers_alpha = read_file(golden / "qB" / "trackers_alpha.json");
    const std::string trackers_beta = read_file(golden / "qB" / "trackers_beta.json");
    const Json write_expected = Json::parse(read_file(golden / "qB" / "write_sequence.json"));

    const std::string alpha = "824d4fa372456f7612990ece9a1dd7366eaf6795";
    const std::string beta = "0c2e7949e11b85bcafed1632a3600ceace31dbc3";
    const std::string gamma = "a39a2e6e637adc2becf1df11249c278736ec2ed8";

    httplib::Server server;
    std::mutex state_mutex;
    std::string scenario = "add_tags";
    std::vector<RecordedRequest> recorded;
    std::map<std::string, int> files_calls;
    std::map<std::string, int> trackers_calls;
    std::atomic<int> info_calls{0};
    std::atomic<int> set_location_status{200};

    server.Post("/api/v2/auth/login", [](const httplib::Request&, httplib::Response& res) {
        res.set_header("Set-Cookie", "SID=golden; Path=/");
        res.set_content("Ok.", "text/plain");
    });
    server.Post("/api/v2/sync/maindata", [&](const httplib::Request& req, httplib::Response& res) {
        const std::string rid = req.get_param_value("rid");
        if (rid == "0") {
            res.set_content(full_json, "application/json");
            return;
        }
        std::lock_guard<std::mutex> lock(state_mutex);
        res.set_content(fixture_response(golden, scenario), "application/json");
    });
    server.Get("/api/v2/torrents/files", [&](const httplib::Request& req, httplib::Response& res) {
        const std::string hash = req.get_param_value("hash");
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            ++files_calls[hash];
        }
        if (hash == alpha) {
            res.set_content(files_alpha, "application/json");
        } else if (hash == beta) {
            res.set_content(files_beta, "application/json");
        } else {
            res.set_content("[]", "application/json");
        }
    });
    server.Get("/api/v2/torrents/trackers", [&](const httplib::Request& req, httplib::Response& res) {
        const std::string hash = req.get_param_value("hash");
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            ++trackers_calls[hash];
        }
        if (hash == alpha) {
            res.set_content(trackers_alpha, "application/json");
        } else if (hash == beta) {
            res.set_content(trackers_beta, "application/json");
        } else {
            res.set_content("[]", "application/json");
        }
    });
    server.Get("/api/v2/torrents/info", [&](const httplib::Request&, httplib::Response& res) {
        ++info_calls;
        const Json full = Json::parse(full_json);
        Json arr = Json::array();
        for (auto it = full.at("torrents").begin(); it != full.at("torrents").end(); ++it) {
            Json item = it.value();
            item["hash"] = it.key();
            arr.push_back(std::move(item));
        }
        res.set_content(arr.dump(), "application/json");
    });
    auto record_post = [&](const std::string& path) {
        server.Post(path, [&, path](const httplib::Request& req, httplib::Response& res) {
            RecordedRequest entry;
            entry.method = "POST";
            entry.path = path;
            entry.query = req.get_param_value("query");
            for (const auto& [k, v] : req.params) entry.form[k] = v;
            {
                std::lock_guard<std::mutex> lock(state_mutex);
                recorded.push_back(std::move(entry));
            }
            res.set_content("", "text/plain");
        });
    };
    for (const std::string path : {"/api/v2/torrents/addTags", "/api/v2/torrents/setCategory",
                                   "/api/v2/torrents/stop", "/api/v2/torrents/start",
                                   "/api/v2/torrents/delete"}) {
        record_post(path);
    }
    server.Post("/api/v2/torrents/setLocation", [&](const httplib::Request& req, httplib::Response& res) {
        RecordedRequest entry;
        entry.method = "POST";
        entry.path = "/api/v2/torrents/setLocation";
        entry.query = req.get_param_value("query");
        for (const auto& [k, v] : req.params) entry.form[k] = v;
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            recorded.push_back(std::move(entry));
        }
        res.status = set_location_status.load();
        res.set_content("", "text/plain");
    });

    const int port = server.bind_to_any_port("127.0.0.1");
    CHECK(port > 0);
    std::thread server_thread([&] { server.listen_after_bind(); });

    auto_qb::contracts::QbConfigView cfg;
    cfg.host = "127.0.0.1";
    cfg.port = port;
    cfg.base_url = "http://127.0.0.1:" + std::to_string(port);
    cfg.username = "u";
    cfg.password = "p";

    // 1. Sync full + incremental golden fixtures through the real QbClient parser/store merge.
    {
        auto_qb::qb_client::QbClient qb(cfg);
        qb.authenticate();
        const auto full = qb.sync_maindata(0, true);
        CHECK_EQ(full.rid, static_cast<std::int64_t>(1));
        CHECK(full.full_update);
        CHECK_EQ(full.torrents.size(), static_cast<std::size_t>(3));
        const auto& a = full.torrents.at(alpha);
        CHECK_EQ(a.name, std::string("cpp-golden-alpha.bin"));
        CHECK_EQ(a.size, static_cast<std::int64_t>(4096));
        CHECK_EQ(a.total_size, static_cast<std::int64_t>(4096));
        CHECK_EQ(a.state, std::string("stalledUP"));
        CHECK_EQ(a.tracker, std::string("http://127.0.0.1:1/announce"));
        CHECK(a.tags.contains("real-fake"));
        CHECK(!a.present_fields.empty());

        // files/trackers lazy cache + invalidation.
        const auto files = qb.torrents_files(alpha);
        CHECK_EQ(files.size(), static_cast<std::size_t>(1));
        CHECK_EQ(files.front().index, 0);
        CHECK_EQ(files.front().name, std::string("cpp-golden-alpha.bin"));
        CHECK_EQ(files.front().size, static_cast<std::int64_t>(4096));
        CHECK(files.front().is_seed);
        CHECK_EQ(files.front().priority, 1);
        const auto files_cached = qb.torrents_files(alpha);
        CHECK_EQ(files_cached.size(), static_cast<std::size_t>(1));
        CHECK_EQ(files_calls[alpha], 1);
        const auto beta_files = qb.torrents_files(beta);
        CHECK_EQ(beta_files.size(), static_cast<std::size_t>(2));
        CHECK_EQ(beta_files[0].name, std::string("cpp-golden-beta/data/payload.bin"));
        CHECK_EQ(beta_files[1].name, std::string("cpp-golden-beta/readme.txt"));
        const auto alpha_trackers = qb.torrents_trackers(alpha);
        CHECK_EQ(alpha_trackers.size(), static_cast<std::size_t>(4));
        CHECK_EQ(alpha_trackers.front().url, std::string("** [DHT] **"));
        CHECK_EQ(alpha_trackers.front().tier, -1);
        CHECK(alpha_trackers.back().url.find("127.0.0.1") != std::string::npos);
        CHECK_EQ(qb.torrents_trackers(alpha).size(), static_cast<std::size_t>(4));
        CHECK_EQ(trackers_calls[alpha], 1);
        qb.invalidate_torrent_cache(alpha);
        CHECK_EQ(qb.torrents_files(alpha).size(), static_cast<std::size_t>(1));
        CHECK_EQ(files_calls[alpha], 2);

        const auto info = qb.torrents_info();
        CHECK_EQ(info.size(), static_cast<std::size_t>(3));
        CHECK_EQ(info_calls.load(), 1);

        // 2. Incremental delta merge preserves untouched fields.
        struct ScenarioExpectation {
            std::string name;
            auto_qb::contracts::TorrentId changed;
            std::string field;
            std::string expected;
            std::string expected_name;
            std::int64_t expected_size;
        };
        const std::vector<ScenarioExpectation> scenarios = {
            {"add_tags", alpha, "tags", "golden-action", "cpp-golden-alpha.bin", 4096},
            {"set_category", beta, "category", "cpp-golden", "cpp-golden-beta", 9664},
            {"pause", alpha, "state", "stoppedUP", "cpp-golden-alpha.bin", 4096},
            {"resume", alpha, "state", "stalledUP", "cpp-golden-alpha.bin", 4096},
        };
        for (const auto& expectation : scenarios) {
            {
                std::lock_guard<std::mutex> lock(state_mutex);
                scenario = expectation.name;
            }
            const auto delta = qb.sync_maindata(1, false);
            CHECK_EQ(delta.rid, static_cast<std::int64_t>(2));
            CHECK(!delta.full_update);
            CHECK_EQ(delta.torrents.size(), static_cast<std::size_t>(1));
            const auto& patch = delta.torrents.at(expectation.changed);
            CHECK(!patch.present_fields.contains("name"));
            CHECK(patch.present_fields.contains(expectation.field));
            auto_qb::torrent_store::TorrentStore store;
            store.apply_sync(full);
            store.apply_sync(delta);
            const auto merged = store.find(expectation.changed);
            CHECK(merged.has_value());
            CHECK_EQ(merged->name, expectation.expected_name);
            CHECK_EQ(merged->size, expectation.expected_size);
            if (expectation.field == "tags") {
                CHECK(merged->tags.contains("golden-action"));
                CHECK(merged->tags.contains("real-fake"));
            } else if (expectation.field == "category") {
                CHECK_EQ(merged->category, expectation.expected);
            } else {
                CHECK_EQ(merged->state, expectation.expected);
            }
        }
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            scenario = "delete";
        }
        const auto deleted = qb.sync_maindata(1, false);
        CHECK_EQ(deleted.removed.size(), static_cast<std::size_t>(1));
        CHECK_EQ(deleted.removed.front(), gamma);
        CHECK_EQ(deleted.tracker_map.at("http://127.0.0.1:1/announce").size(), static_cast<std::size_t>(2));
        auto_qb::torrent_store::TorrentStore delete_store;
        delete_store.apply_sync(full);
        delete_store.apply_sync(deleted);
        CHECK(!delete_store.find(gamma).has_value());
        CHECK(delete_store.find(alpha).has_value());
        CHECK_EQ(delete_store.find(alpha)->name, std::string("cpp-golden-alpha.bin"));
    }

    // 3. WriteActions replay produces exactly the golden HTTP write sequence.
    {
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            recorded.clear();
        }
        auto_qb::qb_client::QbClient qb(cfg);
        qb.authenticate();
        auto_qb::torrent_store::TorrentStore store;
        auto board = std::make_unique<auto_qb::sync_pipeline::StageBoard>();
        auto_qb::sync_pipeline::SyncPipeline pipeline(qb, store, *board);
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            scenario = "set_category";
        }
        pipeline.run_once(false);  // full_update=true; details are fetched on demand, not eagerly
        CHECK_EQ(store.snapshot()->size(), static_cast<std::size_t>(3));
        CHECK_EQ(store.snapshot()->at(alpha).name, std::string("cpp-golden-alpha.bin"));
        CHECK_EQ(files_calls[alpha], 2);
        CHECK_EQ(files_calls[beta], 1);
        CHECK_EQ(trackers_calls[alpha], 1);
        CHECK_EQ(trackers_calls[beta], 0);

        auto_qb::write_actions::WriteActions actions(qb, store);
        CHECK(actions.add_tags({alpha}, {"golden-action"}, false).ok());
        CHECK(actions.set_category({beta}, "cpp-golden", false).ok());
        CHECK(actions.pause_torrents({alpha}, false).ok());
        CHECK(actions.resume_torrents({alpha}, false).ok());
        CHECK(actions.delete_torrents({gamma}, true, false).ok());

        std::vector<RecordedRequest> observed;
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            observed = recorded;
        }
        CHECK_EQ(observed.size(), write_expected.size());
        for (std::size_t i = 0; i < observed.size() && i < write_expected.size(); ++i) {
            const auto& expect = write_expected.at(i);
            CHECK_EQ(observed[i].method, expect.at("method").get<std::string>());
            CHECK_EQ(observed[i].path, expect.at("path").get<std::string>());
            CHECK_EQ(observed[i].query, expect.at("query").get<std::string>());
            std::map<std::string, std::string> expected_form;
            for (auto it = expect.at("form").begin(); it != expect.at("form").end(); ++it) {
                expected_form[it.key()] = it.value().get<std::string>();
            }
            CHECK(observed[i].form == expected_form);
        }
        CHECK_EQ(store.snapshot()->at(alpha).tags.contains("golden-action"), true);
        CHECK_EQ(store.snapshot()->at(beta).category, std::string("cpp-golden"));
        CHECK_EQ(store.snapshot()->at(alpha).name, std::string("cpp-golden-alpha.bin"));
        CHECK_EQ(store.snapshot()->at(alpha).state, std::string("stalledUP"));
        CHECK(!store.snapshot()->contains(gamma));

        // Dry-run must not issue HTTP writes or mutate the store.
        const int requests_before = qb.request_count();
        const std::size_t recorded_before = observed.size();
        CHECK_EQ(actions.add_tags({alpha}, {"dry-only"}, true).detail, std::string("dry_run"));
        CHECK_EQ(actions.set_category({alpha}, "dry-cat", true).detail, std::string("dry_run"));
        CHECK_EQ(actions.pause_torrents({alpha}, true).detail, std::string("dry_run"));
        CHECK_EQ(actions.resume_torrents({alpha}, true).detail, std::string("dry_run"));
        CHECK_EQ(actions.set_location({alpha}, "/dry", true).detail, std::string("dry_run"));
        CHECK_EQ(actions.delete_torrents({alpha}, true, true).detail, std::string("dry_run"));
        CHECK_EQ(qb.request_count(), requests_before);
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            CHECK_EQ(recorded.size(), recorded_before);
        }
        CHECK(!store.snapshot()->at(alpha).tags.contains("dry-only"));
        CHECK_EQ(store.snapshot()->at(beta).category, std::string("cpp-golden"));
        CHECK(store.snapshot()->contains(alpha));

        // set_location non-dry-run: POST path/form, empty location short-circuit, failure receipt
        // without local state mutation.
        const std::string original_save_path = store.snapshot()->at(alpha).save_path;
        const std::string original_beta_save_path = store.snapshot()->at(beta).save_path;
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            recorded.clear();
        }
        const int requests_before_loc = qb.request_count();
        const auto empty_loc = actions.set_location({alpha}, "", false);
        CHECK(empty_loc.ok());
        CHECK_EQ(empty_loc.detail, std::string("noop"));
        CHECK_EQ(qb.request_count(), requests_before_loc);
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            CHECK(recorded.empty());
        }
        const auto ok_loc = actions.set_location({alpha, beta}, "/new path/子", false);
        CHECK(ok_loc.ok());
        CHECK_EQ(ok_loc.action, std::string("set_location"));
        std::vector<RecordedRequest> loc_observed;
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            loc_observed = recorded;
            recorded.clear();
        }
        CHECK_EQ(loc_observed.size(), static_cast<std::size_t>(1));
        CHECK_EQ(loc_observed[0].method, std::string("POST"));
        CHECK_EQ(loc_observed[0].path, std::string("/api/v2/torrents/setLocation"));
        CHECK_EQ(loc_observed[0].form.at("hashes"), alpha + "|" + beta);
        CHECK_EQ(loc_observed[0].form.at("location"), std::string("/new path/子"));
        CHECK_EQ(store.snapshot()->at(alpha).save_path, original_save_path);
        CHECK_EQ(store.snapshot()->at(beta).save_path, original_beta_save_path);

        set_location_status = 500;
        const auto failed_loc = actions.set_location({alpha}, "/fail", false);
        set_location_status = 200;
        CHECK(!failed_loc.ok());
        CHECK_EQ(failed_loc.status, std::string("error"));
        CHECK_EQ(failed_loc.action, std::string("set_location"));
        CHECK(failed_loc.detail.find("500") != std::string::npos);
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            CHECK_EQ(recorded.size(), static_cast<std::size_t>(1));
            recorded.clear();
        }
        CHECK_EQ(store.snapshot()->at(alpha).save_path, original_save_path);
        CHECK(store.snapshot()->contains(alpha));
        CHECK_EQ(store.snapshot()->size(), static_cast<std::size_t>(2));
    }

    server.stop();
    server_thread.join();
    return auto_qb::test::finish("golden_replay");
}