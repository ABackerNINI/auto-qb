#include "test_framework.hpp"

#include <string>
#include <vector>

#include "auto_qb/tracker/module.hpp"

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
    return auto_qb::test::finish("tracker");
}