#include "test_framework.hpp"

#include <atomic>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include <httplib.h>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/ops/module.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "qb_ops_port.hpp"

namespace {

using auto_qb::contracts::QbConfigView;
using auto_qb::ops::SkipReaddOptions;

struct QbStub {
    httplib::Server server;
    std::thread thread;
    int port = 0;
    std::atomic<int> export_mode{0};      // 0: 200 空体; 1: 500
    std::atomic<bool> add_fail{false};
    std::mutex mu;
    std::map<std::string, std::string> add_form;

    QbStub() {
        server.Get("/api/v2/torrents/export", [&](const httplib::Request&, httplib::Response& res) {
            if (export_mode.load() == 1) { res.status = 500; return; }
            res.set_content("", "application/octet-stream");
        });
        server.Get("/api/v2/torrents/info", [&](const httplib::Request&, httplib::Response& res) {
            res.status = 500;
        });
        for (const char* path : {"/api/v2/torrents/delete", "/api/v2/torrents/addTags",
                                 "/api/v2/torrents/start"}) {
            server.Post(path, [&](const httplib::Request&, httplib::Response& res) { res.status = 500; });
        }
        server.Post("/api/v2/torrents/add", [&](const httplib::Request& req, httplib::Response& res) {
            {
                std::lock_guard<std::mutex> lock(mu);
                add_form.clear();
                for (const auto& k : {"ratioLimit", "seedingTimeLimit", "inactiveSeedingTimeLimit",
                                       "shareLimitAction", "shareLimitsMode"}) {
                    if (req.form.has_field(k)) add_form[k] = req.form.get_field(k);
                }
            }
            if (add_fail.load()) { res.status = 500; return; }
            res.set_content("", "application/json");
        });
        port = server.bind_to_any_port("127.0.0.1");
        if (port <= 0) throw std::runtime_error("stub bind failed");
        thread = std::thread([this] { server.listen_after_bind(); });
        server.wait_until_ready();
    }
    ~QbStub() { server.stop(); if (thread.joinable()) thread.join(); }
    std::map<std::string, std::string> form() {
        std::lock_guard<std::mutex> lock(mu); return add_form;
    }
};

void test_ops_port_failure_mapping() {
    QbStub stub;
    QbConfigView cfg;
    cfg.base_url = "http://127.0.0.1:" + std::to_string(stub.port);
    cfg.port = stub.port;
    cfg.api_key = "k";  // 跳过登录, 本地 stub 占位
    auto_qb::qb_client::QbClient qb(cfg);

    const auto_qb::test::ScopedTempDir temp("auto_qb_ops_port");
    auto_qb::app::QbOpsPort port(qb, temp.path().string());

    // export: 空体 / 500 均映射 nullopt, 不外抛。
    CHECK(!port.export_torrent("h").has_value());
    stub.export_mode = 1;
    CHECK(!port.export_torrent("h").has_value());

    // 写动作 500 一律 false; 存在性查询失败透传 nullopt。
    CHECK(!port.delete_torrent("h"));
    CHECK(!port.add_tags("h", {"t"}));
    CHECK(!port.start_torrent("h"));
    CHECK(!port.torrent_exists("h").has_value());

    // 备份写本地成功; 清理路径不存在也吞掉异常。
    const auto backup = port.save_backup("h", "data");
    CHECK(backup.has_value());
    port.remove_backup("nonexistent/path.torrent");
    // 备份目录被普通文件占用 → 写目录失败映射 nullopt, 不外抛。
    {
        std::ofstream blocker(temp.path() / "blocker");
    }
    auto_qb::app::QbOpsPort port_bad(qb, (temp.path() / "blocker").string());
    CHECK(!port_bad.save_backup("h", "x").has_value());

    // 分享限制: >=0 下发, -1 省略; add 失败 false。
    SkipReaddOptions opts;
    opts.ratio_limit = 1.5;
    opts.seeding_time_limit = 120;
    opts.inactive_seeding_time_limit = 60;
    opts.share_limit_action = "Stop";
    opts.share_limits_mode = "MatchAny";
    CHECK(port.add_torrent("h", "data", opts));
    const auto form = stub.form();
    CHECK(form.count("ratioLimit") == 1);
    CHECK(std::abs(std::stod(form.at("ratioLimit")) - 1.5) < 0.001);
    CHECK_EQ(form.at("seedingTimeLimit"), std::string("120"));
    CHECK_EQ(form.at("inactiveSeedingTimeLimit"), std::string("60"));
    CHECK_EQ(form.at("shareLimitAction"), std::string("Stop"));
    CHECK_EQ(form.at("shareLimitsMode"), std::string("MatchAny"));

    SkipReaddOptions def;
    CHECK(port.add_torrent("h", "data", def));
    const auto def_form = stub.form();
    CHECK(def_form.count("ratioLimit") == 0);
    CHECK(def_form.count("seedingTimeLimit") == 0);
    CHECK(def_form.count("inactiveSeedingTimeLimit") == 0);
    CHECK(def_form.count("shareLimitAction") == 0);
    CHECK(def_form.count("shareLimitsMode") == 0);

    stub.add_fail = true;
    CHECK(!port.add_torrent("h", "data", def));
}

}  // namespace

int main() {
    test_ops_port_failure_mapping();
    return auto_qb::test::failures() == 0 ? 0 : 1;
}
