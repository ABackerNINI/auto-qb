#include "test_framework.hpp"

#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <utility>
#include <vector>

#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/rule_parsing.hpp"
#include "auto_qb/contracts/web_ports.hpp"

namespace {

using namespace auto_qb::contracts;
namespace rp = auto_qb::contracts::rule_parsing;

// ---- Batch 1 (A3/A5/D23) compile-time guards -------------------------------------
// Torrent is shared as immutable TorrentRef; implicit copies are deleted and
// clone() is the only explicit copy entry.
static_assert(!std::is_copy_constructible_v<Torrent>);
static_assert(!std::is_copy_assignable_v<Torrent>);
static_assert(std::is_move_constructible_v<Torrent>);
static_assert(std::is_move_assignable_v<Torrent>);
static_assert(std::is_same_v<TorrentRef, std::shared_ptr<const Torrent>>);

// Public read-interface signatures, pinned item by item: returning Torrent by
// value would turn one of these red at compile time.
static_assert(std::is_same_v<decltype(std::declval<const TorrentReadModel&>().snapshot()),
                             std::shared_ptr<const Snapshot>>);
static_assert(std::is_same_v<decltype(std::declval<const TorrentReadModel&>().find(std::declval<const TorrentId&>())),
                             TorrentRef>);
static_assert(std::is_same_v<decltype(std::declval<const TorrentReadModel&>().all_categories()), std::set<std::string>>);
static_assert(std::is_same_v<decltype(std::declval<const TorrentReadModel&>().all_tags()), std::set<std::string>>);
static_assert(std::is_same_v<decltype(std::declval<const TorrentMutations&>().snapshot()),
                             std::shared_ptr<const Snapshot>>);
static_assert(std::is_same_v<decltype(std::declval<const Snapshot&>().find(std::declval<const TorrentId&>())),
                             TorrentRef>);
static_assert(std::is_same_v<decltype(std::declval<const Snapshot&>().at(std::declval<const TorrentId&>())),
                             TorrentRef>);
static_assert(std::is_same_v<decltype(std::declval<const Snapshot&>().contains(std::declval<const TorrentId&>())),
                             bool>);
static_assert(std::is_same_v<decltype(std::declval<const Snapshot&>().size()), std::size_t>);
static_assert(std::is_same_v<decltype(std::declval<const Snapshot&>().empty()), bool>);
static_assert(std::is_same_v<decltype(std::declval<const Snapshot&>().rows()), const std::vector<TorrentRef>&>);
using SnapshotIter = Snapshot::const_iterator;
static_assert(std::is_same_v<decltype(std::declval<const Snapshot&>().begin()), SnapshotIter>);
static_assert(std::is_same_v<decltype(std::declval<const Snapshot&>().end()), SnapshotIter>);
static_assert(std::is_same_v<decltype(*std::declval<const Snapshot&>().begin()), const Torrent&>);
static_assert(std::is_same_v<decltype(std::declval<const SnapshotIter&>().operator->()), const Torrent*>);
static_assert(std::is_same_v<decltype(std::declval<const SnapshotIter&>().ref()), const TorrentRef&>);

// C4: state slices accept the committed state by const reference.
template <typename T>
constexpr bool state_slice_set_takes_const_ref() {
    return std::is_same_v<decltype(&StateSlice<T>::set), void (StateSlice<T>::*)(const T&)>;
}
static_assert(state_slice_set_takes_const_ref<int>());
static_assert(state_slice_set_takes_const_ref<std::string>());

// D23: clone() is the only copy entry for a mutable working copy.
static_assert(std::is_same_v<decltype(std::declval<const Torrent&>().clone()), Torrent>);
static_assert(std::is_same_v<decltype(&Torrent::clone), Torrent (Torrent::*)() const>);

// Snapshot factories hand out immutable snapshots; from_sorted validates the
// already-sorted precondition at runtime.
static_assert(std::is_same_v<decltype(Snapshot::from_sorted(std::declval<std::vector<TorrentRef>>())),
                             std::shared_ptr<const Snapshot>>);
static_assert(!std::is_copy_constructible_v<Snapshot>);
static_assert(!std::is_copy_assignable_v<Snapshot>);

class EmptyTorrentReadModel final : public TorrentReadModel {
public:
    std::shared_ptr<const Snapshot> snapshot() const override { return nullptr; }
    TorrentRef find(const TorrentId&) const override { return nullptr; }
};

class EmptyTorrentMutations final : public TorrentMutations {
public:
    std::shared_ptr<const Snapshot> snapshot() const override { return nullptr; }
    void apply_sync(const SyncResult&) override {}
    void apply_add_tags(const std::vector<TorrentId>&, const std::vector<std::string>&) override {}
    void apply_remove_tags(const std::vector<TorrentId>&, const std::vector<std::string>&) override {}
    void apply_set_category(const std::vector<TorrentId>&, const std::string&) override {}
    void apply_add_category(const std::string&) override {}
    void apply_delete_tags(const std::vector<std::string>& tags) override { delete_tags = tags; }
    void apply_remove(const std::vector<TorrentId>&) override {}
    void apply_set_download_limit(const std::vector<TorrentId>& ids,
                                  std::int64_t bytes) override {
        limit_ids = ids;
        limit_bytes = bytes;
    }
    void apply_set_upload_limit(const std::vector<TorrentId>& ids,
                                std::int64_t bytes) override {
        upload_limit_ids = ids;
        upload_limit_bytes = bytes;
    }

    std::vector<std::string> delete_tags;
    std::vector<TorrentId> limit_ids;
    std::int64_t limit_bytes = -1;
    std::vector<TorrentId> upload_limit_ids;
    std::int64_t upload_limit_bytes = -1;
};

class EmptyQbReadPort final : public QbReadPort {
public:
    SyncResult sync_maindata(std::int64_t, bool) override { return {}; }
    std::string webapi_version() override { return ""; }
    std::vector<Torrent> torrents_info() override { return {}; }
    int file_calls = 0;
    int tracker_calls = 0;

    std::vector<TorrentFile> torrents_files(const TorrentId&) override {
        ++file_calls;
        throw std::runtime_error("files unavailable");
    }
    std::vector<TrackerEntry> torrents_trackers(const TorrentId&) override {
        ++tracker_calls;
        return {};
    }
};

class EmptyWebReadModel final : public WebReadModelPort {
public:
    WebJson state_snapshot() override { return WebJson::object(); }
    WebJson public_config() override { return WebJson::object(); }
    WebJson config_tree() override { return WebJson::object(); }
    WebJson system_info() override { return WebJson::object(); }

    void invalidate_state() override { invalidated = true; }
    void set_config(std::shared_ptr<const ConfigView> config) override {
        received = std::move(config);
    }

    bool invalidated = false;
    std::shared_ptr<const ConfigView> received;
};

void test_contract_defaults_and_errors() {
    EmptyTorrentReadModel read_model;
    CHECK(read_model.all_categories().empty());
    CHECK(read_model.all_tags().empty());

    EmptyTorrentMutations mutations;
    mutations.apply_delete_tags({"a", "b"});
    CHECK_EQ(mutations.delete_tags.size(), 2U);
    mutations.apply_set_download_limit({"h"}, 1234);
    CHECK_EQ(mutations.limit_ids.size(), 1U);
    CHECK_EQ(mutations.limit_bytes, std::int64_t(1234));
    // r2-F16: default empty implementation is a no-op, and virtual dispatch
    // reaches the recording override.
    mutations.TorrentMutations::apply_set_upload_limit({"base"}, 99);
    CHECK(mutations.upload_limit_ids.empty());
    CHECK_EQ(mutations.upload_limit_bytes, std::int64_t(-1));
    TorrentMutations& mutations_port = mutations;
    mutations_port.apply_set_upload_limit({"h1", "h2"}, 4096);
    CHECK_EQ(mutations.upload_limit_ids.size(), 2U);
    CHECK_EQ(mutations.upload_limit_ids[0], std::string("h1"));
    CHECK_EQ(mutations.upload_limit_ids[1], std::string("h2"));
    CHECK_EQ(mutations.upload_limit_bytes, std::int64_t(4096));

    EmptyQbReadPort qb;
    qb.prefetch_details({"h"});  // first file read throws and is swallowed; tracker succeeds.
    CHECK_EQ(qb.file_calls, 1);
    CHECK_EQ(qb.tracker_calls, 1);
    bool export_thrown = false;
    try {
        (void)qb.export_torrent("h");
    } catch (const std::runtime_error&) {
        export_thrown = true;
    }
    CHECK(export_thrown);

    HttpStatusError http_error(429, "rate limited");
    CHECK_EQ(http_error.http_status(), 429);
    CHECK(std::string(http_error.what()).find("rate limited") != std::string::npos);

    RuleActionOutcome ok{RuleActionStatus::Ok, "done"};
    RuleActionOutcome skipped{RuleActionStatus::Skipped, "skipped"};
    RuleActionOutcome unsupported{RuleActionStatus::Unsupported, ""};
    CHECK(ok.ok());
    CHECK(ok.supported());
    CHECK(!skipped.ok());
    CHECK(skipped.supported());
    CHECK(!unsupported.ok());
    CHECK(!unsupported.supported());

    EmptyWebReadModel web;
    CHECK_EQ(web.state_revision(), std::int64_t(0));
    web.invalidate_state();
    CHECK(web.invalidated);
    auto config = std::make_shared<ConfigView>();
    web.set_config(config);
    CHECK(web.received.get() == config.get());
}

void test_rule_parsing_primitives() {
    bool value = false;
    for (const char* raw : {"true", "TRUE", "1", "yes", "on", "y", "t"}) {
        CHECK(rp::parse_bool_text(raw, value));
        CHECK(value);
    }
    for (const char* raw : {"false", "FALSE", "0", "no", "off", "n", "f"}) {
        CHECK(rp::parse_bool_text(raw, value));
        CHECK(!value);
    }
    CHECK(!rp::parse_bool_text("maybe", value));

    double number = 0;
    CHECK(!rp::parse_number_unit("", false, number));
    CHECK(rp::parse_number_unit("1/s", true, number));  // speed slash is a rate separator, not invalid suffix.
    CHECK(!rp::parse_number_unit("nan", false, number));
    CHECK(rp::parse_number_unit("1.5K", false, number));
    CHECK_EQ(number, 1.5 * 1024.0);
    CHECK(rp::parse_number_unit("2MIB", false, number));
    CHECK_EQ(number, 2.0 * 1024.0 * 1024.0);
    CHECK(rp::parse_number_unit("3G", false, number));
    CHECK_EQ(number, 3.0 * 1024.0 * 1024.0 * 1024.0);
    CHECK(rp::parse_number_unit("4T", false, number));
    CHECK(rp::parse_number_unit("5P", false, number));
    CHECK(!rp::parse_number_unit("6X", false, number));

    std::string op, rhs;
    CHECK(rp::parse_compare_expr(" >= 2KiB ", op, rhs));
    CHECK_EQ(op, std::string(">="));
    CHECK_EQ(rhs, std::string("2KiB"));
    for (const char* expr : {"<=1", "==2", "!=3", ">4", "<5", "=6"}) {
        CHECK(rp::parse_compare_expr(expr, op, rhs));
    }
    CHECK(!rp::parse_compare_expr("   ", op, rhs));
    CHECK(!rp::parse_compare_expr(">=", op, rhs));

    using Kind = rp::ValueKind;
    CHECK(rp::parse_rhs_value("12", Kind::Plain, number));
    CHECK(!rp::parse_rhs_value("abc", Kind::Plain, number));
    CHECK(!rp::parse_rhs_value("", Kind::Plain, number));
    CHECK(rp::parse_rhs_value("100K", Kind::Size, number));
    CHECK(rp::parse_rhs_value("1MiB/s", Kind::Speed, number));
    CHECK(rp::parse_rhs_value("1m30s", Kind::Time, number));
    CHECK_EQ(number, 90.0);
    CHECK(rp::parse_rhs_value("1h", Kind::Time, number));
    CHECK_EQ(number, 3600.0);
    CHECK(rp::parse_rhs_value("1d", Kind::Time, number));
    CHECK(rp::parse_rhs_value("1w", Kind::Time, number));
    CHECK(!rp::parse_rhs_value("1x", Kind::Time, number));
    CHECK(!rp::parse_rhs_value("abc", Kind::Time, number));

    CHECK(rp::compare_values(">=", 2, 1));
    CHECK(rp::compare_values("<=", 1, 2));
    CHECK(rp::compare_values(">", 2, 1));
    CHECK(rp::compare_values("<", 1, 2));
    CHECK(rp::compare_values("==", 1, 1));
    CHECK(rp::compare_values("!=", 1, 2));
    CHECK(!rp::compare_values("??", 1, 1));

    bool valid = true;
    CHECK(rp::eval_compare_expr(">=1KiB", 2048, Kind::Size, valid));
    CHECK(valid);
    CHECK(!rp::eval_compare_expr(">=bad", 1, Kind::Size, valid));
    CHECK(!valid);
    CHECK(!rp::eval_compare_expr("empty", 1, Kind::Size, valid));
    CHECK_EQ(rp::parse_time_seconds("2m"), 120.0);
    CHECK_EQ(rp::parse_size_bytes("2K"), 2048.0);
    CHECK_EQ(rp::parse_speed_bytes("2K/s"), 2048.0);
    CHECK(rp::parse_time_seconds("bad") < 0);

    int lo = 0, hi = 0;
    CHECK(rp::parse_int_range("*", 1, 10, lo, hi));
    CHECK_EQ(lo, 1);
    CHECK_EQ(hi, 10);
    CHECK(rp::parse_int_range("5", 1, 10, lo, hi));
    CHECK_EQ(lo, 5);
    CHECK_EQ(hi, 5);
    CHECK(rp::parse_int_range("2-8", 1, 10, lo, hi));
    CHECK_EQ(lo, 2);
    CHECK_EQ(hi, 8);
    for (const char* bad : {"0", "11", "8-2", "1-a", "a-3", "3-99"}) {
        CHECK(!rp::parse_int_range(bad, 1, 10, lo, hi));
    }

    int minutes = -1;
    CHECK(rp::parse_clock_minutes(" 09:30 ", minutes));
    CHECK_EQ(minutes, 570);
    for (const char* bad : {"9", ":30", "9:", "24:00", "9:60", "ab:cd"}) {
        CHECK(!rp::parse_clock_minutes(bad, minutes));
    }

    const auto& attrs = rp::state_attrs();
    CHECK_EQ(attrs.size(), 7U);
    CHECK_EQ(attrs.front(), std::string("is_downloading"));
}

TorrentRef make_snapshot_row(const std::string& id) {
    Torrent t;
    t.id = id;
    t.name = "name-" + id;
    return std::make_shared<const Torrent>(std::move(t));
}

void test_snapshot_shared_view_contract() {
    Snapshot empty;
    CHECK(empty.empty());
    CHECK_EQ(empty.size(), 0U);
    CHECK(empty.find("missing") == nullptr);
    CHECK(!empty.contains("missing"));
    CHECK(empty.begin() == empty.end());
    bool threw = false;
    try {
        (void)empty.at("missing");
    } catch (const std::out_of_range&) {
        threw = true;
    }
    CHECK(threw);

    // Rows are ordered by record id regardless of insertion order.
    Snapshot snap(std::vector<TorrentRef>{make_snapshot_row("b"), make_snapshot_row("a"), make_snapshot_row("c")});
    CHECK_EQ(snap.size(), static_cast<std::size_t>(3));
    std::vector<std::string> ids;
    for (const Torrent& t : snap) ids.push_back(t.id);
    CHECK(ids == std::vector<std::string>({"a", "b", "c"}));
    CHECK_EQ(snap.find("b")->name, std::string("name-b"));
    CHECK(snap.contains("c"));
    CHECK(!snap.contains("d"));
    CHECK_EQ(snap.at("a")->name, std::string("name-a"));
    // Iteration and lookups hand out the shared record itself, not a copy.
    CHECK(snap.at("a") == snap.find("a"));
    CHECK(snap.at("a").get() == &*snap.begin());

    bool duplicate_rejected = false;
    try {
        Snapshot bad(std::vector<TorrentRef>{make_snapshot_row("x"), make_snapshot_row("x")});
        (void)bad;
    } catch (const std::invalid_argument&) {
        duplicate_rejected = true;
    }
    CHECK(duplicate_rejected);

    bool null_rejected = false;
    try {
        Snapshot bad(std::vector<TorrentRef>{make_snapshot_row("y"), nullptr});
        (void)bad;
    } catch (const std::invalid_argument&) {
        null_rejected = true;
    }
    CHECK(null_rejected);
}

void test_snapshot_from_sorted_contract() {
    auto none = Snapshot::from_sorted({});
    CHECK(none != nullptr);
    CHECK(none->empty());
    CHECK_EQ(none->size(), 0U);
    CHECK(none->begin() == none->end());
    CHECK(none->find("a") == nullptr);

    auto from_sorted = Snapshot::from_sorted(
        std::vector<TorrentRef>{make_snapshot_row("a"), make_snapshot_row("b"), make_snapshot_row("c")});
    CHECK_EQ(from_sorted->size(), 3U);
    std::vector<std::string> ids;
    for (const Torrent& t : *from_sorted) ids.push_back(t.id);
    CHECK(ids == std::vector<std::string>({"a", "b", "c"}));
    CHECK_EQ(from_sorted->find("b")->name, std::string("name-b"));
    CHECK_EQ(from_sorted->at("c")->name, std::string("name-c"));
    CHECK(from_sorted->at("a").get() == &*from_sorted->begin());

    // Equivalence with the sorting constructor on already-sorted input.
    Snapshot sorted_ctor(
        std::vector<TorrentRef>{make_snapshot_row("a"), make_snapshot_row("b"), make_snapshot_row("c")});
    CHECK_EQ(sorted_ctor.size(), from_sorted->size());
    CHECK_EQ(sorted_ctor.find("b")->name, from_sorted->find("b")->name);

    auto rejects = [](std::vector<TorrentRef> rows) {
        try {
            (void)Snapshot::from_sorted(std::move(rows));
            return false;
        } catch (const std::invalid_argument&) {
            return true;
        }
    };
    // The no-sort factory checks its precondition at runtime, Release included.
    CHECK(rejects(std::vector<TorrentRef>{make_snapshot_row("b"), make_snapshot_row("a")}));
    CHECK(rejects(std::vector<TorrentRef>{make_snapshot_row("a"), make_snapshot_row("a")}));
    CHECK(rejects(std::vector<TorrentRef>{make_snapshot_row("a"), nullptr}));
}

}  // namespace

int main() {
    test_contract_defaults_and_errors();
    test_rule_parsing_primitives();
    test_snapshot_shared_view_contract();
    test_snapshot_from_sorted_contract();
    return auto_qb::test::failures() == 0 ? 0 : 1;
}
