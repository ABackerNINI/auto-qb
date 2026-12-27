#include <string>
#include <vector>

#include "doctest/doctest.h"

#include "gtm/orch_platform.hpp"

namespace {

struct ParseResult {
    bool ok = false;
    bool https = false;
    std::string host;
    int port = 0;
    std::string path;
    std::string error;
};

ParseResult parse(const std::string& endpoint) {
    ParseResult r;
    r.ok = gtm::orch::parse_http_endpoint(endpoint, r.https, r.host, r.port, r.path, r.error);
    return r;
}

}  // namespace

TEST_CASE("parse_http_endpoint accepts default ports, explicit ports and IPv6 literals") {
    {
        const auto r = parse("http://example.com");
        CHECK(r.ok);
        CHECK_FALSE(r.https);
        CHECK(r.host == "example.com");
        CHECK(r.port == 80);
        CHECK(r.path == "/");
        CHECK(r.error.empty());
    }
    {
        const auto r = parse("HTTPS://Example.COM:443/a/b?x=1#frag");
        CHECK(r.ok);
        CHECK(r.https);
        CHECK(r.host == "Example.COM");
        CHECK(r.port == 443);
        CHECK(r.path == "/a/b?x=1#frag");
    }
    {
        const auto r = parse("https://example.com:65535/notify");
        CHECK(r.ok);
        CHECK(r.https);
        CHECK(r.host == "example.com");
        CHECK(r.port == 65535);
        CHECK(r.path == "/notify");
    }
    {
        const auto r = parse("http://[::1]:8080/x");
        CHECK(r.ok);
        CHECK_FALSE(r.https);
        CHECK(r.host == "::1");
        CHECK(r.port == 8080);
        CHECK(r.path == "/x");
    }
    {
        const auto r = parse("https://[2001:db8::1]/");
        CHECK(r.ok);
        CHECK(r.https);
        CHECK(r.host == "2001:db8::1");
        CHECK(r.port == 443);
    }
    {
        const auto r = parse("http://example.com:/");  // 空端口按默认端口处理
        CHECK(r.ok);
        CHECK(r.host == "example.com");
        CHECK(r.port == 80);
        CHECK(r.path == "/");
    }
    // 恰好 2048 字符上限(7 scheme + 2040 host + 1 slash)
    {
        const auto r = parse("http://" + std::string(2040, 'a') + "/");
        CHECK(r.ok);
        CHECK(r.host.size() == 2040);
        CHECK(r.port == 80);
    }
}

TEST_CASE("parse_http_endpoint rejects bad ports, IPv6 syntax, userinfo and oversized URLs") {
    for (const std::string& url : {
             "http://example.com:0/",
             "http://example.com:65536/",
             "http://example.com:123456/",
             "http://example.com:99999999999999999999/",
             "http://example.com:80a/",
             "http://example.com:-1/",
         }) {
        const auto r = parse(url);
        INFO(url);
        CHECK_FALSE(r.ok);
        CHECK(r.error.find("端口") != std::string::npos);
        CHECK(r.port == 0);
    }
    for (const std::string& url : {"http://[::1/", "http://[::1]bad/", "http://[not:hex]/"}) {
        const auto r = parse(url);
        INFO(url);
        CHECK_FALSE(r.ok);
        CHECK_FALSE(r.error.empty());
    }
    CHECK(parse("http://[::1/").error.find("右括号") != std::string::npos);
    for (const std::string& url : std::vector<std::string>{
             "http://user@example.com/",
             "http://example.com@evil/",
             "http://",
             "ftp://example.com/",
             "example.com/notify",
             "http://exa mple.com/",
             "http://a\tb/",
             std::string(2049, 'a'),
         }) {
        const auto r = parse(url);
        INFO(url);
        CHECK_FALSE(r.ok);
        CHECK_FALSE(r.error.empty());
    }
    CHECK(parse(std::string(2049, 'a')).error.find("endpoint 非法") != std::string::npos);
}

TEST_CASE("HttpPusher::push catches serialization exceptions and reports endpoint failures") {
    auto pusher = gtm::orch::make_http_pusher();
    REQUIRE(pusher != nullptr);

    // nlohmann::json::dump 默认 strict UTF-8: 非法 UTF-8 载荷在 push 内部抛 type_error, 必须被捕获。
    nlohmann::json bad_event = {{"payload", std::string("\xFF\xFE", 2)}};
    std::string error;
    CHECK_FALSE(pusher->push("http://127.0.0.1:9/notify", "tok", bad_event, 0.2, error));
    CHECK(error.find("通知推送异常") != std::string::npos);
    CHECK(error.find("type_error") != std::string::npos);

    error.clear();
    CHECK_FALSE(pusher->push("bad-endpoint", "tok", nlohmann::json::object(), 0.2, error));
    CHECK(error.find("http(s)") != std::string::npos);

    // 端口未被监听: 网络失败经 httplib::Result 错误返回, 不抛异常。
    error.clear();
    CHECK_FALSE(pusher->push("http://127.0.0.1:1/notify", "tok", nlohmann::json::object(), 0.2, error));
    CHECK_FALSE(error.empty());
}
