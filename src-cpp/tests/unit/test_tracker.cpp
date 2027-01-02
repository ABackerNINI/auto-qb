#include "test_framework.hpp"

#include <memory>
#include <string>
#include <utility>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/tracker/module.hpp"

namespace {

class FakeReadModel final : public auto_qb::contracts::TorrentReadModel {
public:
    void set(const auto_qb::contracts::Torrent& torrent) {
        snap_ = auto_qb::contracts::Snapshot::from_sorted(
            {std::make_shared<const auto_qb::contracts::Torrent>(torrent.clone())});
    }
    std::shared_ptr<const auto_qb::contracts::Snapshot> snapshot() const override { return snap_; }
    auto_qb::contracts::TorrentRef find(const auto_qb::contracts::TorrentId& id) const override {
        return snap_ ? snap_->find(id) : nullptr;
    }

private:
    std::shared_ptr<const auto_qb::contracts::Snapshot> snap_;
};

struct LimitCall {
    std::string action;
    int value = 0;
};

class FakeWrites final : public auto_qb::contracts::WriteActionsPort {
public:
    auto_qb::contracts::WriteReceipt add_tags(const std::vector<auto_qb::contracts::TorrentId>&,
                                              const std::vector<std::string>&, bool) override {
        return {};
    }
    auto_qb::contracts::WriteReceipt remove_tags(const std::vector<auto_qb::contracts::TorrentId>&,
                                                 const std::vector<std::string>&, bool) override {
        return {};
    }
    auto_qb::contracts::WriteReceipt delete_tags(const std::vector<std::string>&, bool) override {
        return {};
    }
    auto_qb::contracts::WriteReceipt create_category(const std::string&, bool) override { return {}; }
    auto_qb::contracts::WriteReceipt set_category(const std::vector<auto_qb::contracts::TorrentId>&,
                                                  const std::string&, bool) override {
        return {};
    }
    auto_qb::contracts::WriteReceipt pause_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
                                                    bool) override {
        return {};
    }
    auto_qb::contracts::WriteReceipt resume_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
                                                     bool) override {
        return {};
    }
    auto_qb::contracts::WriteReceipt set_location(const std::vector<auto_qb::contracts::TorrentId>&,
                                                  const std::string&, bool) override {
        return {};
    }
    auto_qb::contracts::WriteReceipt delete_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
                                                     bool, bool) override {
        return {};
    }
    auto_qb::contracts::WriteReceipt set_upload_limit(
        const std::vector<auto_qb::contracts::TorrentId>&, int value, bool) override {
        calls.push_back({"upload", value});
        return {"ok", "set_upload_limit"};
    }
    auto_qb::contracts::WriteReceipt set_download_limit(
        const std::vector<auto_qb::contracts::TorrentId>&, int value, bool) override {
        calls.push_back({"download", value});
        return {"ok", "set_download_limit"};
    }
    std::vector<LimitCall> calls;
};

}  // namespace

int main() {
    using auto_qb::contracts::TrackerConfigView;
    TrackerConfigView first;
    first.name = "alpha";
    first.domains = {"tracker.example.com", "Example.NET"};
    TrackerConfigView second;
    second.name = "beta";
    second.domains = {"beta.org"};
    TrackerConfigView third;
    third.name = "suffix-trap";
    third.domains = {"tracker.com"};
    const std::vector<TrackerConfigView> configs = {first, second, third};

    // Exact, subdomain, case-insensitive, port/path/userinfo normalization.
    CHECK(auto_qb::tracker::tracker_hosts({"https://TRACKER.example.com:8080/announce?x=1"}) ==
          std::vector<std::string>({"tracker.example.com"}));
    CHECK(auto_qb::tracker::tracker_hosts({"udp://sub.example.net:6969/announce", "http://user:pw@Beta.ORG/a"}) ==
          std::vector<std::string>({"sub.example.net", "beta.org"}));
    const auto matched = auto_qb::tracker::match_tracker_confs(
        configs, {"https://sub.tracker.example.com/announce", "udp://x.example.net:80/a", "http://beta.org/announce"});
    // tracker.com must not match sub.tracker.example.com (dot-boundary suffix only).
    CHECK_EQ(matched.size(), static_cast<std::size_t>(2));
    CHECK_EQ(matched[0].name, std::string("alpha"));
    CHECK_EQ(matched[1].name, std::string("beta"));

    // No match on empty/unknown domains; suffix must be dot-boundary (eviltracker.com != tracker.com).
    CHECK(auto_qb::tracker::match_tracker_confs(configs, {"http://eviltracker.com/announce"}).empty());
    const auto suffix_ok = auto_qb::tracker::match_tracker_confs(configs, {"https://a.tracker.com/announce"});
    CHECK_EQ(suffix_ok.size(), static_cast<std::size_t>(1));
    CHECK_EQ(suffix_ok[0].name, std::string("suffix-trap"));
    CHECK(auto_qb::tracker::match_tracker_confs(configs, {}).empty());
    // Same tracker config appears once even if multiple URLs/domains match.
    CHECK_EQ(auto_qb::tracker::match_tracker_confs(configs, {"http://tracker.example.com/a", "http://example.net/b"})
                 .size(),
             static_cast<std::size_t>(1));
    // IPv6 bracket host normalized without brackets (matches Python urlparse.hostname).
    CHECK(auto_qb::tracker::tracker_hosts({"http://[2001:db8::1]:8080/announce"}) ==
          std::vector<std::string>({"2001:db8::1"}));
    TrackerConfigView ipv6;
    ipv6.name = "ipv6";
    ipv6.domains = {"2001:db8::1"};
    const auto ipv6_matched = auto_qb::tracker::match_tracker_confs(
        {ipv6}, {"http://[2001:db8::1]:8080/announce", "udp://[2001:db8::1]:6969/a"});
    CHECK_EQ(ipv6_matched.size(), static_cast<std::size_t>(1));
    CHECK_EQ(ipv6_matched[0].name, std::string("ipv6"));

    // python infra.utils.is_manual_speed_limit parity: odd KiB/s is manual.
    CHECK(auto_qb::tracker::is_manual_speed_limit(2001 * 1024));
    CHECK(auto_qb::tracker::is_manual_speed_limit(1024));
    CHECK(!auto_qb::tracker::is_manual_speed_limit(2000 * 1024));
    CHECK(!auto_qb::tracker::is_manual_speed_limit(0));

    auto config = std::make_shared<auto_qb::contracts::ConfigView>();
    TrackerConfigView limited;
    limited.name = "alpha";
    limited.domains = {"tracker.example.com"};
    limited.upload_speed_limit = 2000 * 1024;
    limited.download_speed_limit = 3000 * 1024;
    config->trackers = {limited};

    FakeReadModel store;
    FakeWrites writes;
    auto_qb::tracker::TrackerModule module(
        config, store, writes,
        [](const auto_qb::contracts::TorrentId&) {
            return std::vector<std::string>{"https://sub.tracker.example.com/announce",
                                            "udp://other.org:6969/announce"};
        });

    auto_qb::contracts::Torrent torrent;
    torrent.id = "H1";
    torrent.name = "release";
    store.set(torrent);
    module.on_torrent_added({"H1", false});
    CHECK_EQ(writes.calls.size(), static_cast<std::size_t>(2));
    CHECK_EQ(writes.calls[0].action, std::string("upload"));
    CHECK_EQ(writes.calls[0].value, 2000 * 1024);
    CHECK_EQ(writes.calls[1].action, std::string("download"));
    CHECK_EQ(writes.calls[1].value, 3000 * 1024);

    // Manual speed limit is never overwritten; equal limit is a no-op.
    writes.calls.clear();
    torrent.up_limit = 2001 * 1024;  // odd KiB/s: manual
    torrent.dl_limit = 3000 * 1024;  // equal to configured limit
    store.set(torrent);
    module.on_torrent_added({"H1", false});
    CHECK(writes.calls.empty());

    // Dry run performs zero writes.
    writes.calls.clear();
    torrent.up_limit = 0;
    torrent.dl_limit = 0;
    store.set(torrent);
    module.on_torrent_added({"H1", true});
    CHECK(writes.calls.empty());

    // Unmatched torrent performs zero writes.
    module.set_config(std::make_shared<auto_qb::contracts::ConfigView>());
    module.on_torrent_added({"H1", false});
    CHECK(writes.calls.empty());

    return auto_qb::test::finish("tracker");
}