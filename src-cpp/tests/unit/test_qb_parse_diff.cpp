// Differential harness for the qb_client response parsers (plan cpp-acceptance-perf
// batch 6, E1).
//
// The frozen baseline under fixtures/qb_parse_diff/baseline records what the
// previous nlohmann implementation produced: every corpus case's parsed DTO
// (all fields + present_fields) and its throw/no-throw outcome (exception kind +
// full what text). Baseline is captured against the old nlohmann parser via a
// temporary standalone harness copied from the committed nlohmann source; the
// harness is removed after capture and is not part of the shipped build. The
// default mode runs the current simdjson on-demand parser over the same corpus
// and compares each case against that baseline. Corpus bodies + manifest are
// generated offline by src-cpp/tools/qb_parse_diff_fixtures.py.
//
// Parser-library internal failure messages (malformed/truncated/non-UTF-8 bodies)
// are not portable across the parser swap; those baseline records carry
// parser_internal=true and only the outcome + exception category are compared.
// Messages the application itself raises (wrong top-level shape labels, the
// transfer missing-numeric-field message) are compared as full strings.
//
// Usage:
//   test_qb_parse_diff <fixture-dir>            compare against baseline
//   test_qb_parse_diff <fixture-dir> --capture rewrite baseline outputs

#include "test_framework.hpp"

#include <nlohmann/json.hpp>

#include <algorithm>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

#include "auto_qb/contracts/types.hpp"
#include "auto_qb/qb_client/parse.hpp"

namespace fs = std::filesystem;
using Json = nlohmann::ordered_json;

namespace {

Json torrent_to_json(const auto_qb::contracts::Torrent& t) {
    Json j;
    j["id"] = t.id;
    j["name"] = t.name;
    j["hash_v1"] = t.hash_v1;
    j["hash_v2"] = t.hash_v2;
    j["save_path"] = t.save_path;
    j["content_path"] = t.content_path;
    j["root_path"] = t.root_path;
    j["category"] = t.category;
    j["comment"] = t.comment;
    j["created_by"] = t.created_by;
    j["tags"] = Json::array();
    for (const auto& tag : t.tags) j["tags"].push_back(tag);
    j["state"] = t.state;
    j["tracker"] = t.tracker;
    j["size"] = t.size;
    j["total_size"] = t.total_size;
    j["total_wasted"] = t.total_wasted;
    j["amount_left"] = t.amount_left;
    j["downloaded"] = t.downloaded;
    j["uploaded"] = t.uploaded;
    j["download_speed"] = t.download_speed;
    j["dl_limit"] = t.dl_limit;
    j["up_limit"] = t.up_limit;
    j["added_on"] = t.added_on;
    j["completion_on"] = t.completion_on;
    j["seeding_time"] = t.seeding_time;
    j["seeding_time_limit"] = t.seeding_time_limit;
    j["eta"] = t.eta;
    j["progress"] = t.progress;
    j["ratio"] = t.ratio;
    j["ratio_limit"] = t.ratio_limit;
    j["availability"] = t.availability;
    j["priority"] = t.priority;
    j["num_seeds"] = t.num_seeds;
    j["num_complete"] = t.num_complete;
    j["connections_count"] = t.connections_count;
    j["connections_limit"] = t.connections_limit;
    j["pieces_have"] = t.pieces_have;
    j["pieces_num"] = t.pieces_num;
    j["piece_size"] = t.piece_size;
    j["trackers_count"] = t.trackers_count;
    j["auto_tmm"] = t.auto_tmm;
    j["seq_dl"] = t.seq_dl;
    j["super_seeding"] = t.super_seeding;
    j["force_start"] = t.force_start;
    j["is_private"] = t.is_private;
    j["has_metadata"] = t.has_metadata;
    j["has_tracker_error"] = t.has_tracker_error;
    j["has_tracker_warning"] = t.has_tracker_warning;
    std::vector<std::string> present(t.present_fields.begin(), t.present_fields.end());
    std::sort(present.begin(), present.end());
    j["present_fields"] = Json(present);
    return j;
}

Json file_to_json(const auto_qb::contracts::TorrentFile& f) {
    Json j;
    j["index"] = f.index;
    j["name"] = f.name;
    j["size"] = f.size;
    j["progress"] = f.progress;
    j["priority"] = f.priority;
    j["is_seed"] = f.is_seed;
    return j;
}

Json endpoint_to_json(const auto_qb::contracts::TrackerEndpoint& e) {
    Json j;
    j["name"] = e.name;
    j["status"] = e.status;
    j["bt_version"] = e.bt_version;
    j["num_downloaded"] = e.num_downloaded;
    j["num_leeches"] = e.num_leeches;
    j["msg"] = e.msg;
    j["updating"] = e.updating;
    return j;
}

Json tracker_to_json(const auto_qb::contracts::TrackerEntry& e) {
    Json j;
    j["url"] = e.url;
    j["msg"] = e.msg;
    j["tier"] = e.tier;
    j["status"] = e.status;
    j["num_downloaded"] = e.num_downloaded;
    j["num_leeches"] = e.num_leeches;
    j["has_updating"] = e.has_updating;
    j["updating"] = e.updating;
    j["endpoints"] = Json::array();
    for (const auto& ep : e.endpoints) j["endpoints"].push_back(endpoint_to_json(ep));
    return j;
}

Json sync_result_to_json(const auto_qb::contracts::SyncResult& r) {
    Json j;
    j["rid"] = r.rid;
    j["full_update"] = r.full_update;
    j["torrents"] = Json::object();
    for (const auto& [id, torrent] : r.torrents) j["torrents"][id] = torrent_to_json(torrent);
    j["removed"] = Json::array();
    for (const auto& id : r.removed) j["removed"].push_back(id);
    j["tracker_map"] = Json::object();
    for (const auto& [key, ids] : r.tracker_map) {
        Json arr = Json::array();
        for (const auto& id : ids) arr.push_back(id);
        j["tracker_map"][key] = arr;
    }
    j["categories"] = Json::object();
    for (const auto& [key, value] : r.categories) j["categories"][key] = value;
    j["tags"] = Json::array();
    for (const auto& tag : r.tags) j["tags"].push_back(tag);
    return j;
}

Json limits_to_json(const auto_qb::contracts::GlobalSpeedLimits& l) {
    Json j;
    j["upload_bytes_per_second"] = l.upload_bytes_per_second.has_value()
        ? Json(*l.upload_bytes_per_second) : Json(nullptr);
    j["download_bytes_per_second"] = l.download_bytes_per_second.has_value()
        ? Json(*l.download_bytes_per_second) : Json(nullptr);
    return j;
}

struct Outcome {
    bool threw = false;
    std::string kind;
    std::string what;
    Json value;
};

Outcome run_case(const std::string& endpoint, const std::string& body) {
    Outcome out;
    try {
        if (endpoint == "maindata") {
            out.value = sync_result_to_json(auto_qb::qb_client::parse::sync_maindata(body, true));
        } else if (endpoint == "info") {
            const auto torrents = auto_qb::qb_client::parse::torrents_info(body);
            out.value = Json::array();
            for (const auto& t : torrents) out.value.push_back(torrent_to_json(t));
        } else if (endpoint == "files") {
            const auto files = auto_qb::qb_client::parse::torrents_files(body);
            out.value = Json::array();
            for (const auto& f : files) out.value.push_back(file_to_json(f));
        } else if (endpoint == "trackers") {
            const auto entries = auto_qb::qb_client::parse::torrents_trackers(body);
            out.value = Json::array();
            for (const auto& e : entries) out.value.push_back(tracker_to_json(e));
        } else if (endpoint == "transfer") {
            out.value = limits_to_json(auto_qb::qb_client::parse::transfer_info(body));
        } else {
            throw std::runtime_error("unknown endpoint: " + endpoint);
        }
    } catch (const std::runtime_error& e) {
        out.threw = true;
        out.kind = "runtime_error";
        out.what = e.what();
    } catch (const std::exception& e) {
        out.threw = true;
        out.kind = "exception";
        out.what = e.what();
    }
    return out;
}

std::string read_body(const fs::path& corpus_dir, const std::string& id) {
    std::ifstream in(corpus_dir / (id + ".body"), std::ios::binary);
    std::string bytes((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    return bytes;
}

Json read_json(const fs::path& p) {
    std::ifstream in(p);
    Json j;
    in >> j;
    return j;
}

void write_json(const fs::path& p, const Json& j) {
    std::ofstream out(p, std::ios::binary | std::ios::trunc);
    out << j.dump(2);
}

bool same_integer(const Json& expected, const Json& actual, std::string& diff) {
    const bool e_unsigned = expected.is_number_unsigned();
    const bool a_unsigned = actual.is_number_unsigned();
    // Unsigned values compare natively as uint64; signed values natively as
    // int64. Neither route narrows through the other integer type, so values
    // above INT64_MAX are not wrapped through an implementation-defined cast.
    if (e_unsigned && a_unsigned) {
        if (expected.get<std::uint64_t>() != actual.get<std::uint64_t>()) {
            diff = "uint64 mismatch expected=" + expected.dump() + " actual=" + actual.dump();
            return false;
        }
        return true;
    }
    if (!e_unsigned && !a_unsigned) {
        if (expected.get<std::int64_t>() != actual.get<std::int64_t>()) {
            diff = "int64 mismatch expected=" + expected.dump() + " actual=" + actual.dump();
            return false;
        }
        return true;
    }
    // Mixed signed/unsigned: only comparable when both fit int64; a value above
    // INT64_MAX on either side cannot be represented and is a mismatch.
    const auto fits_i64 = [](const Json& v) {
        return v.is_number_integer() || v.get<std::uint64_t>() <= static_cast<std::uint64_t>(INT64_MAX);
    };
    if (!fits_i64(expected) || !fits_i64(actual)) {
        diff = "mixed-sign integer mismatch expected=" + expected.dump() + " actual=" + actual.dump();
        return false;
    }
    if (expected.get<std::int64_t>() != actual.get<std::int64_t>()) {
        diff = "integer mismatch expected=" + expected.dump() + " actual=" + actual.dump();
        return false;
    }
    return true;
}

bool same_value(const Json& expected, const Json& actual, std::string& diff) {
    // Integer numbers compare natively as int64/uint64; only floating-point
    // values go through double, so large integers beyond 2^53 keep precision.
    if (expected.is_number() && actual.is_number()) {
        const bool e_int = expected.is_number_integer() || expected.is_number_unsigned();
        const bool a_int = actual.is_number_integer() || actual.is_number_unsigned();
        if (e_int && a_int) return same_integer(expected, actual, diff);
        const double e = expected.get<double>();
        const double a = actual.get<double>();
        if (e != a) {
            diff = "number mismatch expected=" + expected.dump() + " actual=" + actual.dump();
            return false;
        }
        return true;
    }
    if (expected.type() != actual.type()) {
        diff = "type mismatch expected=" + expected.dump() + " actual=" + actual.dump();
        return false;
    }
    if (expected.is_object()) {
        for (auto it = expected.begin(); it != expected.end(); ++it) {
            if (!actual.contains(it.key())) {
                diff = "missing field " + it.key();
                return false;
            }
            std::string child;
            if (!same_value(it.value(), actual.at(it.key()), child)) {
                diff = it.key() + ": " + child;
                return false;
            }
        }
        for (auto it = actual.begin(); it != actual.end(); ++it) {
            if (!expected.contains(it.key())) {
                diff = "unexpected field " + it.key();
                return false;
            }
        }
        return true;
    }
    if (expected.is_array()) {
        if (expected.size() != actual.size()) {
            diff = "array length mismatch expected=" + std::to_string(expected.size()) +
                   " actual=" + std::to_string(actual.size());
            return false;
        }
        for (std::size_t i = 0; i < expected.size(); ++i) {
            std::string child;
            if (!same_value(expected[i], actual[i], child)) {
                diff = "[" + std::to_string(i) + "]: " + child;
                return false;
            }
        }
        return true;
    }
    if (expected != actual) {
        diff = "value mismatch expected=" + expected.dump() + " actual=" + actual.dump();
        return false;
    }
    return true;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) {
        std::cerr << "usage: test_qb_parse_diff <fixture-dir> [--capture]\n";
        return 2;
    }
    const fs::path fixture_dir = argv[1];
    const bool capture = argc >= 3 && std::string(argv[2]) == "--capture";
    const fs::path corpus_dir = fixture_dir / "corpus";
    const fs::path baseline_dir = fixture_dir / "baseline";
    if (capture) fs::create_directories(baseline_dir);

    const Json manifest = read_json(fixture_dir / "manifest.json");
    int checked = 0;
    for (const auto& case_entry : manifest["cases"]) {
        const std::string id = case_entry["id"].get<std::string>();
        const std::string endpoint = case_entry["endpoint"].get<std::string>();
        const std::string body = read_body(corpus_dir, id);
        const Outcome outcome = run_case(endpoint, body);

        Json record;
        record["id"] = id;
        record["endpoint"] = endpoint;
        record["threw"] = outcome.threw;
        record["error_type"] = outcome.kind;
        record["what"] = outcome.what;
        record["value"] = outcome.value;

        if (capture) {
            write_json(baseline_dir / (id + ".json"), record);
            ++checked;
            continue;
        }

        const Json expected = read_json(baseline_dir / (id + ".json"));
        if (expected["threw"].get<bool>() != outcome.threw) {
            CHECK(false);
            std::cerr << "  [" << id << "] threw mismatch expected="
                      << expected["threw"].dump() << " actual=" << outcome.threw << "\n";
            continue;
        }
        if (outcome.threw) {
            if (expected["error_type"].get<std::string>() != outcome.kind) {
                CHECK(false);
                std::cerr << "  [" << id << "] exception kind expected="
                          << expected["error_type"].dump() << " actual=" << outcome.kind << "\n";
            }
            // Parser-library internal failure text is not portable across the
            // nlohmann -> simdjson swap; the baseline flags such cases and only
            // the throw/no-throw outcome and exception category are locked.
            const bool parser_internal =
                expected.contains("parser_internal") && expected["parser_internal"].get<bool>();
            if (!parser_internal && expected["what"].get<std::string>() != outcome.what) {
                CHECK(false);
                std::cerr << "  [" << id << "] message expected="
                          << expected["what"].dump() << " actual=" << outcome.what << "\n";
            }
            continue;
        }
        std::string diff;
        if (!same_value(expected["value"], outcome.value, diff)) {
            CHECK(false);
            std::cerr << "  [" << id << "] " << diff << "\n";
        }
        ++checked;
    }

    if (capture) std::cout << "[CAPTURE] " << checked << " baseline cases written\n";
    return auto_qb::test::finish("qb_parse_diff");
}
