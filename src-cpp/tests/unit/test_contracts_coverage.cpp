#include "test_framework.hpp"

#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/rule_parsing.hpp"
#include "auto_qb/contracts/web_ports.hpp"

namespace {

using namespace auto_qb::contracts;
namespace rp = auto_qb::contracts::rule_parsing;

class EmptyTorrentReadModel final : public TorrentReadModel {
public:
    std::shared_ptr<const Snapshot> snapshot() const override { return nullptr; }
    std::optional<Torrent> find(const TorrentId&) const override { return std::nullopt; }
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

    std::vector<std::string> delete_tags;
    std::vector<TorrentId> limit_ids;
    std::int64_t limit_bytes = -1;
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

}  // namespace

int main() {
    test_contract_defaults_and_errors();
    test_rule_parsing_primitives();
    return auto_qb::test::failures() == 0 ? 0 : 1;
}
