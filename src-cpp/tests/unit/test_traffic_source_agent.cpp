#include "test_framework.hpp"

#include <cassert>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <functional>
#include <optional>
#include <stdexcept>
#include <string>
#include <thread>

#include <httplib.h>

#include "auto_qb/contracts/config_views.hpp"
#include "traffic_agent_port.hpp"
#include "traffic_agent_runtime.hpp"
#include "traffic_subscription_pump.hpp"
#include "web_tool_bridge.hpp"

namespace {
using Json = auto_qb::contracts::WebJson;
namespace app = auto_qb::app;
namespace fs = std::filesystem;

auto_qb::contracts::ConfigView make_cfg(const std::string& provider) {
    auto_qb::contracts::ConfigView c;
    c.traffic_source.enabled = true;
    c.traffic_source.provider = provider;
    c.web.enabled = true;
    c.web.token = "secret";
    return c;
}

app::BridgeEndpoint sample_ep() {
    app::BridgeEndpoint ep;
    ep.base_url = "http://127.0.0.1:9123";
    ep.token = "secret";
    ep.token_path = "/data/monitor.token";
    ep.data_dir = "/data";
    ep.version = "1.2.3";
    ep.pid = 4242;
    ep.autostart_registered = true;
    return ep;
}

// 装配一个可注入时钟/探活/解析/拉起的 agent。
struct AgentHarness {
    double now = 0.0;
    std::vector<std::string> probe_calls;
    std::optional<app::BridgeEndpoint> probe_ep;
    bool probe_available = true;
    std::optional<app::LaunchTarget> target;
    bool resolver_available = true;
    int launches = 0;
    bool launcher_throws = false;
    bool launcher_throws_int = false;
    int resolver_calls = 0;

    app::TrafficSourceAgent build() {
        auto clock = [&] { return now; };
        auto probe = [&](const std::string& provider) -> std::optional<app::BridgeEndpoint> {
            probe_calls.push_back(provider);
            if (!probe_available) return std::nullopt;
            return probe_ep;
        };
        auto resolver = [&](const auto&, bool) -> std::optional<app::LaunchTarget> {
            ++resolver_calls;
            return resolver_available ? target : std::nullopt;
        };
        auto launcher = [&](const app::LaunchTarget&) {
            ++launches;
            if (launcher_throws_int) throw 42;
            if (launcher_throws) throw std::runtime_error("boom");
        };
        return app::TrafficSourceAgent(std::move(clock), std::move(probe), std::move(resolver),
                                       std::move(launcher));
    }
};

void test_ensure_running_alive_short_circuit() {
    AgentHarness h;
    h.probe_ep = sample_ep();
    auto agent = h.build();
    auto ep = agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK(ep.has_value());
    CHECK_EQ(h.probe_calls.size(), static_cast<size_t>(1));
    CHECK_EQ(h.resolver_calls, 0);
    CHECK_EQ(h.launches, 0);
}

void test_disabled_does_not_probe() {
    AgentHarness h;
    auto agent = h.build();
    auto ep = agent.ensure_running(make_cfg("global_traffic_monitor"), false);
    CHECK(!ep.has_value());
    CHECK_EQ(h.probe_calls.size(), static_cast<size_t>(0));
    CHECK_EQ(h.resolver_calls, 0);
    CHECK_EQ(h.launches, 0);
}

void test_window_wait_then_failure_backoff() {
    AgentHarness h;
    h.probe_ep.reset();
    h.target = app::LaunchTarget{"/tools/launch.cmd", false, "launcher"};
    auto agent = h.build();

    // 首启拉起: 120s 窗口。
    auto first = agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK(!first.has_value());
    CHECK_EQ(h.launches, 1);
    CHECK_EQ(h.resolver_calls, 1);

    // 窗口内继续等, 不再拉起。
    h.now = 60.0;
    auto within = agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK(!within.has_value());
    CHECK_EQ(h.launches, 1);

    // 窗口耗尽: 记失败 + 30s 退避, 不再拉起。
    h.now = 121.0;
    auto exhausted = agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK(!exhausted.has_value());
    CHECK_EQ(h.launches, 1);

    // 退避中: 不调解析器、不拉起。
    h.now = 140.0;
    auto backing = agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK(!backing.has_value());
    CHECK_EQ(h.resolver_calls, 1);
}

void test_not_installed_backoff() {
    AgentHarness h;
    h.probe_ep.reset();
    h.resolver_available = false;
    auto agent = h.build();
    auto ep = agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK(!ep.has_value());
    CHECK_EQ(h.resolver_calls, 1);
    CHECK_EQ(h.launches, 0);

    // 退避 30s 内不再解析。
    h.now = 10.0;
    agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK_EQ(h.resolver_calls, 1);
}

void test_launch_failure_backoff() {
    AgentHarness h;
    h.probe_ep.reset();
    h.target = app::LaunchTarget{"/tools/launch.cmd", false, "launcher"};
    h.launcher_throws = true;
    auto agent = h.build();
    auto ep = agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK(!ep.has_value());
    CHECK_EQ(h.launches, 1);

    // 失败后退避中, 不重试拉起。
    h.now = 5.0;
    agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK_EQ(h.launches, 1);
}

void test_status_five_states() {
    AgentHarness h;
    h.probe_ep = sample_ep();
    h.target = app::LaunchTarget{"/tools/launch.cmd", false, "launcher"};

    // ready: 探活可达; 顶层镜像字段与 endpoint 子对象一致。
    auto ready = h.build();
    Json s = ready.status(make_cfg("global_traffic_monitor"));
    CHECK_EQ(s.value("state", ""), std::string("ready"));
    CHECK_EQ(s.value("version", ""), std::string("1.2.3"));
    CHECK_EQ(s.value("pid", 0), static_cast<std::int64_t>(4242));
    CHECK_EQ(s.value("data_dir", ""), std::string("/data"));
    CHECK(s.value("autostart_registered", false));
    CHECK(s["autostart_error"].is_null());
    CHECK_EQ(s.value("error", ""), std::string(""));
    CHECK_EQ(s.value("retry_s", -1.0), 0.0);
    CHECK(s["claim_note"].is_null());
    const Json ep = s["endpoint"];
    CHECK_EQ(ep.value("version", ""), std::string("1.2.3"));
    CHECK_EQ(ep.value("pid", 0), static_cast<std::int64_t>(4242));
    CHECK_EQ(ep.value("data_dir", ""), std::string("/data"));
    CHECK(ep.value("autostart_registered", false));

    // not_installed: 解析不到目标。
    AgentHarness h2;
    h2.probe_ep.reset();
    h2.resolver_available = false;
    auto not_installed = h2.build();
    Json s2 = not_installed.status(make_cfg("global_traffic_monitor"));
    CHECK_EQ(s2.value("state", ""), std::string("not_installed"));

    // launching: 拉起后窗口内。
    AgentHarness h3;
    h3.probe_ep.reset();
    h3.target = app::LaunchTarget{"/tools/launch.cmd", false, "launcher"};
    auto launching = h3.build();
    launching.ensure_running(make_cfg("global_traffic_monitor"), true);
    h3.now = 5.0;
    Json s3 = launching.status(make_cfg("global_traffic_monitor"));
    CHECK_EQ(s3.value("state", ""), std::string("launching"));
    CHECK(s3.value("retry_s", 0.0) > 0.0);

    // launch_failed: 窗口耗尽 + 退避中; retry_s>0。
    AgentHarness h4;
    h4.probe_ep.reset();
    h4.target = app::LaunchTarget{"/tools/launch.cmd", false, "launcher"};
    auto failed = h4.build();
    failed.ensure_running(make_cfg("global_traffic_monitor"), true);  // 拉起
    h4.now = 121.0;
    failed.ensure_running(make_cfg("global_traffic_monitor"), true);  // 耗尽 -> 失败退避
    Json s4 = failed.status(make_cfg("global_traffic_monitor"));
    CHECK_EQ(s4.value("state", ""), std::string("launch_failed"));
    CHECK(!s4.value("error", "").empty());
    CHECK(s4.value("retry_s", 0.0) > 0.0);

    // not_running: 有目标、无失败记忆、不在窗口/退避; error 为空。
    AgentHarness h5;
    h5.probe_ep.reset();
    h5.target = app::LaunchTarget{"/tools/launch.cmd", false, "launcher"};
    auto idle = h5.build();
    Json s5 = idle.status(make_cfg("global_traffic_monitor"));
    CHECK_EQ(s5.value("state", ""), std::string("not_running"));
    CHECK_EQ(s5.value("error", ""), std::string(""));
}

void test_request_relaunch_clears_backoff() {
    AgentHarness h;
    h.probe_ep.reset();
    h.resolver_available = false;  // 未安装 -> 进入退避
    auto agent = h.build();
    agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK_EQ(h.resolver_calls, 1);

    h.now = 10.0;
    agent.ensure_running(make_cfg("global_traffic_monitor"), true);  // 退避中, 不解析
    CHECK_EQ(h.resolver_calls, 1);

    agent.request_relaunch();  // 清退避
    agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK_EQ(h.resolver_calls, 2);
}

void test_fetch_last_spike_matrix() {
    // 可达 + 有 spike。
    auto reachable = [&] {
        return std::pair<bool, std::optional<Json>>{true, Json{{"up_bytes", 1}}};
    };
    app::TrafficSourceAgent agent(
        [] { return 0.0; }, [](const auto&) { return std::nullopt; },
        [](const auto&, bool) { return std::nullopt; }, [](const auto&) {}, reachable);
    auto spike = agent.fetch_last_spike();
    CHECK(spike.has_value());
    CHECK(spike->contains("up_bytes"));

    // 可达无键 -> nullopt 内容但 reachable=true。
    auto reachable_empty = [&] { return std::pair<bool, std::optional<Json>>{true, std::nullopt}; };
    app::TrafficSourceAgent agent2(
        [] { return 0.0; }, [](const auto&) { return std::nullopt; },
        [](const auto&, bool) { return std::nullopt; }, [](const auto&) {}, reachable_empty);
    auto spike2 = agent2.fetch_last_spike();
    CHECK(!spike2.has_value());

    // 不可达 -> nullopt。
    auto unreachable = [&] { return std::pair<bool, std::optional<Json>>{false, std::nullopt}; };
    app::TrafficSourceAgent agent3(
        [] { return 0.0; }, [](const auto&) { return std::nullopt; },
        [](const auto&, bool) { return std::nullopt; }, [](const auto&) {}, unreachable);
    auto spike3 = agent3.fetch_last_spike();
    CHECK(!spike3.has_value());
}

// 端口 fetch_last_spike_reachable 三例钉住首参透传: 不可达 {false,nullopt} / 可达无键 {true,nullopt} /
// 可达有键 {true,spike}。
void test_port_fetch_last_spike_reachable_matrix() {
    const auto cfg = make_cfg("global_traffic_monitor");
    auto load = [cfg] { return cfg; };
    auto mk = [&](app::AgentFetch f) {
        return app::RealTrafficAgentPort(
            load, [] { return 0.0; }, [](const auto&) { return std::optional<app::BridgeEndpoint>{}; },
            [](const auto&, bool) { return std::optional<app::LaunchTarget>{}; },
            [](const auto&) {}, std::move(f));
    };

    {
        auto r = mk([] { return std::pair<bool, std::optional<Json>>{false, std::nullopt}; })
                     .fetch_last_spike_reachable();
        CHECK(!r.first);
        CHECK(!r.second.has_value());
    }
    {
        auto r = mk([] { return std::pair<bool, std::optional<Json>>{true, std::nullopt}; })
                     .fetch_last_spike_reachable();
        CHECK(r.first);
        CHECK(!r.second.has_value());
    }
    {
        Json spike{{"up_bytes", 3}};
        auto r = mk([spike] { return std::pair<bool, std::optional<Json>>{true, spike}; })
                     .fetch_last_spike_reachable();
        CHECK(r.first);
        CHECK(r.second.has_value());
        CHECK_EQ(r.second->value("up_bytes", 0), static_cast<std::int64_t>(3));
    }
}

void test_resolve_launch_target_filesystem() {
    auto_qb::contracts::TrafficSourceConfigView view;
    // 显式 tool_exe 存在 -> 直接执行目标。
    const fs::path exe = auto_qb::test::make_temp_dir("gtm-exe") / "tool.exe";
    std::ofstream(exe) << "x";
    view.global_traffic_monitor.tool_exe = exe.string();
    const auto by_exe = app::resolve_launch_target(view, false);
    CHECK(by_exe.has_value());
    CHECK(by_exe->is_exe);

    // tool_dir 内平台启动器存在 -> 启动器目标。
    auto_qb::contracts::TrafficSourceConfigView view2;
    const fs::path dir = auto_qb::test::make_temp_dir("gtm-dir");
#ifdef _WIN32
    const fs::path launcher = dir / "launch.cmd";
#else
    const fs::path launcher = dir / "launch.sh";
#endif
    std::ofstream(launcher) << "x";
    view2.global_traffic_monitor.tool_dir = dir.string();
    const auto by_dir = app::resolve_launch_target(view2, false);
    CHECK(by_dir.has_value());
    CHECK(!by_dir->is_exe);

#ifndef _WIN32
    // gtm-c++ Windows-only: 非 Windows 上按未安装降级, 不解析拉起目标。
    app::TrafficSourceConfigView cpp_view;
    cpp_view.global_traffic_monitor_cpp.tool_dir = dir.string();
    const auto cpp = app::resolve_launch_target(cpp_view, true);
    CHECK(!cpp.has_value());
#endif
}

#ifdef _WIN32
constexpr const char* kLauncherName = "launch.cmd";
constexpr const char* kClaimName = "claim.cmd";
#else
constexpr const char* kLauncherName = "launch.sh";
constexpr const char* kClaimName = "claim.sh";
#endif

// 搭仓库态: <root>/src-cpp 标记 + <root>/tools/<leaf>/<launcher> 规则文件。
fs::path make_tool_tree(const fs::path& root, bool cpp, const char* launcher, bool mark = true) {
    const fs::path tool = root / "tools" / (cpp ? "global-traffic-monitor-cpp" : "global-traffic-monitor");
    fs::create_directories(tool);
    std::ofstream(tool / launcher) << "x";
    if (mark) fs::create_directories(root / "src-cpp");
    return tool;
}

void test_default_tool_dir_ancestor() {
    const fs::path root = auto_qb::test::make_temp_dir("gtm-repo");
    const fs::path tool = make_tool_tree(root, false, kLauncherName);
    // 深 3 层的 exe 种子: root/a/b/c/exe。
    const fs::path deep = root / "a" / "b" / "c";
    fs::create_directories(deep);
    const fs::path exe = deep / "exe";
    std::ofstream(exe) << "x";

    const auto def = app::default_tool_dir(false, exe);
    CHECK(def.has_value());
    CHECK_EQ(*def, tool);

    // cpp 叶子目录。
    const fs::path root2 = auto_qb::test::make_temp_dir("gtm-repo-cpp");
    const fs::path tool2 = make_tool_tree(root2, true, kLauncherName);
    const auto def_cpp = app::default_tool_dir(true, root2 / "x" / "y");
    CHECK(def_cpp.has_value());
    CHECK_EQ(*def_cpp, tool2);

    // 缺目录 -> nullopt。
    const fs::path bare = auto_qb::test::make_temp_dir("gtm-bare");
    CHECK(!app::default_tool_dir(false, bare / "exe").has_value());

    // 有 tools 布局但无 src-cpp 仓库标记 -> 不命中(防任意祖先预置布局)。
    const fs::path nomark = auto_qb::test::make_temp_dir("gtm-nomark");
    make_tool_tree(nomark, false, kLauncherName, false);
    CHECK(!app::default_tool_dir(false, nomark / "exe").has_value());

    // 深度超限(>6 级)不命中。
    fs::path deep_root = auto_qb::test::make_temp_dir("gtm-deep");
    fs::path cur = deep_root;
    for (int i = 0; i < 8; ++i) { cur = cur / "d"; fs::create_directories(cur); }
    make_tool_tree(deep_root, false, kLauncherName);
    CHECK(!app::default_tool_dir(false, cur / "exe").has_value());
}

void test_resolve_launch_default_dir() {
    const fs::path root = auto_qb::test::make_temp_dir("gtm-launch-def");
    const fs::path tool = make_tool_tree(root, false, kLauncherName);
    const fs::path exe_seed = root / "a" / "b" / "exe";
    fs::create_directories(exe_seed.parent_path());
    std::ofstream(exe_seed) << "x";

    auto_qb::contracts::TrafficSourceConfigView view;  // tool_exe/tool_dir 均空
    const auto target = app::resolve_launch_target(view, false, exe_seed);
    CHECK(target.has_value());
    CHECK_EQ(target->path, (tool / kLauncherName).string());
    CHECK(!target->is_exe);

    // launcher 同名条目是目录(非规则文件) -> 不命中。
    const fs::path root2 = auto_qb::test::make_temp_dir("gtm-launch-dir");
    fs::create_directories(root2 / "tools" / "global-traffic-monitor" / kLauncherName);
    const auto bad = app::resolve_launch_target(view, false, root2 / "exe");
    CHECK(!bad.has_value());
}

void test_resolve_claim_priority_default() {
    const fs::path root = auto_qb::test::make_temp_dir("gtm-claim-def");
    const fs::path tool = make_tool_tree(root, false, kClaimName);
    const fs::path exe_seed = root / "a" / "exe";
    fs::create_directories(exe_seed.parent_path());
    std::ofstream(exe_seed) << "x";

    // 1) tool_exe 同目录优先。
    const fs::path exe_dir = root / "exe-dir";
    fs::create_directories(exe_dir);
    const fs::path exe = exe_dir / "tool.exe";
    std::ofstream(exe) << "x";
    std::ofstream(exe_dir / kClaimName) << "x";
    const auto by_exe = app::resolve_claim_target(exe.string(), "", false, exe_seed);
    CHECK(by_exe.has_value());
    CHECK_EQ(by_exe->path, (exe_dir / kClaimName).string());

    // 2) tool_dir 次之。
    const fs::path dir2 = root / "dir2";
    fs::create_directories(dir2);
    std::ofstream(dir2 / kClaimName) << "x";
    const auto by_dir = app::resolve_claim_target("", dir2.string(), false, exe_seed);
    CHECK(by_dir.has_value());
    CHECK_EQ(by_dir->path, (dir2 / kClaimName).string());

    // 3) 默认目录兜底。
    const auto by_def = app::resolve_claim_target("", "", false, exe_seed);
    CHECK(by_def.has_value());
    CHECK_EQ(by_def->path, (tool / kClaimName).string());

    // 4) cpp provider 选 cpp 默认目录。
    const fs::path root3 = auto_qb::test::make_temp_dir("gtm-claim-cpp");
    const fs::path tool3 = make_tool_tree(root3, true, kClaimName);
    const auto cpp_def = app::resolve_claim_target("", "", true, root3 / "e");
    CHECK(cpp_def.has_value());
    CHECK_EQ(cpp_def->path, (tool3 / kClaimName).string());
}

void test_real_port_relaunch_guard() {
    auto cur = std::make_shared<auto_qb::contracts::ConfigView>(make_cfg("global_traffic_monitor"));
    auto load = [cur] { return *cur; };
    int probe = 0, resolve = 0, launch = 0;
    auto probe_f = [&](const auto&) -> std::optional<app::BridgeEndpoint> { ++probe; return std::nullopt; };
    auto resolver = [&](const auto&, bool) -> std::optional<app::LaunchTarget> {
        ++resolve;
        return std::nullopt;
    };
    auto launcher = [&](const app::LaunchTarget&) { ++launch; };
    app::RealTrafficAgentPort port(load, [] { return 0.0; }, probe_f, resolver, launcher);

    // desired 成立 -> 接受重拉; ensure_running 消费意图后走到探活。
    CHECK(port.request_relaunch());
    port.ensure_running(*cur);
    CHECK(probe >= 1);

    // desired 四条件逐个翻假: request_relaunch=false, 且 ensure_running 不探活/解析/拉起。
    const auto original = *cur;
    auto variant = [&](const std::function<void(auto_qb::contracts::ConfigView&)>& mutate) {
        auto c = original;
        mutate(c);
        *cur = c;
        app::RealTrafficAgentPort p2(load, [] { return 0.0; }, probe_f, resolver, launcher);
        CHECK(!p2.request_relaunch());
        const int p0 = probe, r0 = resolve, l0 = launch;
        p2.ensure_running(c);
        CHECK_EQ(probe, p0);
        CHECK_EQ(resolve, r0);
        CHECK_EQ(launch, l0);
        *cur = original;
    };
    variant([](auto_qb::contracts::ConfigView& c) { c.traffic_source.enabled = false; });
    variant([](auto_qb::contracts::ConfigView& c) { c.traffic_source.provider = "traffic_monitor"; });
    variant([](auto_qb::contracts::ConfigView& c) { c.web.enabled = false; });
    variant([](auto_qb::contracts::ConfigView& c) { c.web.token = ""; });
}

void test_port_relaunch_clears_backoff() {
    auto cur = std::make_shared<auto_qb::contracts::ConfigView>(make_cfg("global_traffic_monitor"));
    auto load = [cur] { return *cur; };
    int probe = 0, resolve = 0, launch = 0;
    auto probe_f = [&](const auto&) -> std::optional<app::BridgeEndpoint> { ++probe; return std::nullopt; };
    auto resolver = [&](const auto&, bool) -> std::optional<app::LaunchTarget> {
        ++resolve;
        return std::nullopt;
    };
    auto launcher = [&](const app::LaunchTarget&) { ++launch; };
    app::RealTrafficAgentPort port(load, [] { return 0.0; }, probe_f, resolver, launcher);

    // 前两轮: resolver 解析不到进退避, 计数 1。
    port.ensure_running(*cur);
    port.ensure_running(*cur);
    CHECK_EQ(resolve, 1);

    // request_relaunch 消费意图清退避; 下一轮 ensure_running 重新解析, 计数回 2。
    CHECK(port.request_relaunch());
    port.ensure_running(*cur);
    CHECK_EQ(resolve, 2);
}

// F1: 泵 × RealTrafficAgentPort 真实绑定链: 泵唯一消费待促标志并传 force, 真正落到 agent.request_relaunch。
void test_pump_port_chain_relaunch_single_consume() {
    auto cur = std::make_shared<auto_qb::contracts::ConfigView>(make_cfg("global_traffic_monitor"));
    auto load = [cur] { return *cur; };
    int probe = 0, resolve = 0, launch = 0;
    auto probe_f = [&](const std::string&) -> std::optional<app::BridgeEndpoint> { ++probe; return std::nullopt; };
    auto resolver = [&](const auto&, bool) -> std::optional<app::LaunchTarget> { ++resolve; return std::nullopt; };
    auto launcher = [&](const app::LaunchTarget&) { ++launch; };
    app::RealTrafficAgentPort port(load, [] { return 0.0; }, probe_f, resolver, launcher);

    auto pump_call = [&](const std::string&, const std::string&, const std::string&, const std::string&,
                         const Json&) -> app::PumpCallResult {
        app::PumpCallResult r;
        r.reachable = true; r.status = 200;
        Json b; b["id"] = "sub-1"; r.body = b;
        return r;
    };
    auto pump = app::TrafficSubscriptionPump(
        [&port](const auto& c, bool force) { return port.ensure_running(c, force); },
        [&port] { return port.consume_relaunch(); },
        pump_call,
        [](const std::string&) { return "tool-secret"; },
        [] { return 0.0; });

    pump.tick(*cur, false);  // 第一轮 ensure: 解析不到进退避, resolve=1。
    CHECK_EQ(resolve, 1);
    pump.tick(*cur, false);  // 退避节流挡住, 不重复解析。
    CHECK_EQ(resolve, 1);

    CHECK(port.request_relaunch());  // HTTP 线程置待促意图。
    pump.tick(*cur, false);  // 泵唯一消费标志并传 force 下去, 绕过节流 -> agent 真正重拉清退避。
    CHECK_EQ(resolve, 2);
    CHECK(!port.relaunch_pending());
}

// F11: desired 假时 ensure_running 清待促标志并返 nullopt; 转真后旧标志不重复触达。
void test_port_desired_false_clears_relaunch_flag() {
    auto cur = std::make_shared<auto_qb::contracts::ConfigView>(make_cfg("global_traffic_monitor"));
    auto load = [cur] { return *cur; };
    int probe = 0, resolve = 0, launch = 0;
    auto probe_f = [&](const std::string&) -> std::optional<app::BridgeEndpoint> { ++probe; return std::nullopt; };
    auto resolver = [&](const auto&, bool) -> std::optional<app::LaunchTarget> { ++resolve; return std::nullopt; };
    auto launcher = [&](const app::LaunchTarget&) { ++launch; };
    app::RealTrafficAgentPort port(load, [] { return 0.0; }, probe_f, resolver, launcher);

    CHECK(port.request_relaunch());  // HTTP 线程置位。
    auto off = make_cfg("global_traffic_monitor");
    off.traffic_source.enabled = false;
    const auto ep = port.ensure_running(off, false);
    CHECK(!ep.has_value());
    CHECK(!port.relaunch_pending());  // desired 假: 标志已清。
    CHECK_EQ(probe, 0);
    CHECK_EQ(resolve, 0);
    CHECK_EQ(launch, 0);

    // 转真: 旧标志已清, 正常走一轮探活/解析, 不被旧标志重复触达。
    const auto ep2 = port.ensure_running(*cur, false);
    CHECK(ep2.has_value() || resolve == 1);
    CHECK_EQ(resolve, 1);
    CHECK(!port.relaunch_pending());
}

void test_steady_window_ten_seconds() {
    AgentHarness h;
    h.probe_ep.reset();
    h.target = app::LaunchTarget{"/tools/launch.cmd", false, "launcher"};
    auto agent = h.build();

    // 首启: 120s 窗口。
    agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK_EQ(h.launches, 1);
    h.now = 121.0;  // 首启窗口耗尽 -> 失败退避 30s。
    agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    Json s1 = agent.status(make_cfg("global_traffic_monitor"));
    CHECK_EQ(s1.value("state", ""), std::string("launch_failed"));

    // 退避过期后第二轮拉起: 常态窗口 10s(与首启 120s 区分)。
    h.now = 152.0;
    agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK_EQ(h.launches, 2);
    Json s2 = agent.status(make_cfg("global_traffic_monitor"));
    CHECK_EQ(s2.value("state", ""), std::string("launching"));
    const double retry = s2.value("retry_s", -1.0);
    CHECK(retry > 0.0 && retry <= 10.0);
}

void test_assemble_launch() {
    app::LaunchTarget exe{"/opt/gtm/bin/tool", true, "exe"};
    auto a = app::assemble_launch(exe);
    CHECK_EQ(a.argv.size(), static_cast<size_t>(1));
    CHECK_EQ(a.argv[0], std::string("/opt/gtm/bin/tool"));
    CHECK_EQ(a.cwd, std::string("/opt/gtm/bin"));
    CHECK(a.detached);

    app::LaunchTarget sh{"/tmp/tools/launch.cmd", false, "launcher"};
    auto b = app::assemble_launch(sh);
    CHECK_EQ(b.cwd, std::string("/tmp/tools"));
    CHECK(b.detached);
#ifdef _WIN32
    CHECK_EQ(b.argv[0], std::string("cmd.exe"));
    CHECK_EQ(b.argv[1], std::string("/d"));
    CHECK_EQ(b.argv[2], std::string("/s"));
    CHECK_EQ(b.argv[3], std::string("/c"));
    CHECK_EQ(b.argv[4], std::string("/tmp/tools/launch.cmd"));
#else
    CHECK_EQ(b.argv[0], std::string("/bin/sh"));
    CHECK_EQ(b.argv[1], std::string("/tmp/tools/launch.cmd"));
#endif
#ifdef _WIN32
    CHECK_EQ(app::win_quote_arg("C:\\tools with space\\launch.cmd"),
             std::string("\"C:\\tools with space\\launch.cmd\""));
    // launch_detached 与 claim 共用同一命令行: 单空格 / 多空格 / 内嵌引号逐字一致; % 拒绝。
    CHECK_EQ(*app::win_launcher_cmdline("C:\\tools with space\\launch.cmd"),
             std::string(R"(cmd.exe /d /s /c ""C:\tools with space\launch.cmd"")"));
    CHECK_EQ(*app::win_launcher_cmdline("C:\\a  b\\launch.cmd"),
             std::string(R"(cmd.exe /d /s /c ""C:\a  b\launch.cmd"")"));
    CHECK_EQ(*app::win_launcher_cmdline("C:\\a\"b\\launch.cmd"),
             std::string(R"(cmd.exe /d /s /c ""C:\a\"b\launch.cmd"")"));
    CHECK(!app::win_launcher_cmdline("C:\\%USERPROFILE%\\launch.cmd").has_value());
#endif
}

void test_recovery_clears_failure() {
    AgentHarness h;
    h.probe_ep.reset();
    h.target = app::LaunchTarget{"/tools/l.cmd", false, "l"};
    auto agent = h.build();
    agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    h.now = 121.0;
    agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    Json before = agent.status(make_cfg("global_traffic_monitor"));
    CHECK_EQ(before.value("state", ""), std::string("launch_failed"));

    // 探活恢复: 失败记忆与退避清空, 回到 ready。
    h.probe_ep = sample_ep();
    h.now = 152.0;
    auto ep = agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK(ep.has_value());
    Json after = agent.status(make_cfg("global_traffic_monitor"));
    CHECK_EQ(after.value("state", ""), std::string("ready"));
    CHECK_EQ(after.value("error", ""), std::string(""));
    CHECK(after["claim_note"].is_null());
}

void test_resolve_launch_fallback() {
    auto_qb::test::ScopedTempDir temp{"gtm-fallback"};
    const fs::path dir = temp.path() / "tool";
    fs::create_directories(dir);
#ifdef _WIN32
    const fs::path launcher = dir / "launch.cmd";
#else
    const fs::path launcher = dir / "launch.sh";
#endif
    std::ofstream(launcher) << "x";

    auto build = [&](const std::string& exe) {
        auto_qb::contracts::TrafficSourceConfigView v;
        v.global_traffic_monitor.tool_exe = exe;
        v.global_traffic_monitor.tool_dir = dir.string();
        return app::resolve_launch_target(v, false);
    };

    // tool_exe 不存在 / 家目录展开 / 相对路径 / 指向目录 -> 均回落 tool_dir 启动器。
    CHECK(build("/nonexistent/tool.exe").has_value());
    CHECK(build("~/tool.exe").has_value());
    CHECK(build("rel/tool.exe").has_value());
    CHECK(build(dir.string()).has_value());

    std::error_code ec;
    const fs::path broken = temp.path() / "broken.exe";
    fs::create_symlink(broken, temp.path() / "ghost.exe", ec);
    if (!ec) {
        auto_qb::contracts::TrafficSourceConfigView v;
        v.global_traffic_monitor.tool_exe = (temp.path() / "ghost.exe").string();
        v.global_traffic_monitor.tool_dir = dir.string();
        CHECK(app::resolve_launch_target(v, false).has_value());  // 破损 symlink 不命中, 回落 tool_dir
    }
}

void test_agent_tick_throttle() {
    using clk = std::chrono::steady_clock;
    const auto t0 = clk::now();
    clk::time_point last{};  // 纪元零值: 首轮视为尚未触发
    // once=true(无事件循环) 不触发。
    CHECK(!app::agent_tick_due(true, t0, last, 3.0));
    // 首次触发; 节流窗口内不重复; 满 3s 再触发。
    CHECK(app::agent_tick_due(false, t0, last, 3.0));
    CHECK(!app::agent_tick_due(false, t0, last, 3.0));
    const auto later = t0 + std::chrono::seconds(4);
    CHECK(app::agent_tick_due(false, later, last, 3.0));
}

void test_discover_negative_gates() {
    auto_qb::test::ScopedTempDir temp{"gtm-discover-neg"};
    const fs::path pointer = temp.path() / "pointer";
    const fs::path data = pointer / "data";
    fs::create_directories(data);
    std::ofstream(data / "monitor.token") << "secret-123";
    const std::string dir = pointer.string();

    auto write = [&](const Json& j) {
        std::ofstream(pointer / "endpoint.json") << j.dump();
    };
    auto valid = [&](Json j) {
        if (!j.contains("schema")) j["schema"] = 1;
        if (!j.contains("host")) j["host"] = "127.0.0.1";
        if (!j.contains("port")) j["port"] = 9123;
        if (!j.contains("data_dir")) j["data_dir"] = data.string();
        if (!j.contains("token_path")) j["token_path"] = (data / "monitor.token").string();
        write(j);
    };

    valid({});
    CHECK(app::discover_tool_endpoint("global_traffic_monitor", dir).has_value());

    // schema != 1
    valid({{"schema", 2}});
    CHECK(!app::discover_tool_endpoint("global_traffic_monitor", dir).has_value());
    // 端口越界
    valid({{"port", 0}});
    CHECK(!app::discover_tool_endpoint("global_traffic_monitor", dir).has_value());
    valid({{"port", 65536}});
    CHECK(!app::discover_tool_endpoint("global_traffic_monitor", dir).has_value());
    // token_path 非绝对
    valid({{"token_path", "data/monitor.token"}});
    CHECK(!app::discover_tool_endpoint("global_traffic_monitor", dir).has_value());
    // token_path 越出 data_dir
    valid({{"token_path", (temp.path() / "other.token").string()}});
    CHECK(!app::discover_tool_endpoint("global_traffic_monitor", dir).has_value());
    // token 空 / 含非法字符
    std::ofstream(data / "monitor.token") << "";
    valid({});
    CHECK(!app::discover_tool_endpoint("global_traffic_monitor", dir).has_value());
    std::ofstream(data / "monitor.token") << "bad\r\ntoken";
    valid({});
    CHECK(!app::discover_tool_endpoint("global_traffic_monitor", dir).has_value());
}

void test_probe_fetch_http_matrix() {
    httplib::Server stub;
    int status = 200;
    std::string body = "{}";
    stub.Get("/status", [&](const httplib::Request&, httplib::Response& res) {
        res.status = status;
        res.set_content(body, "application/json");
    });
    const int port = stub.bind_to_any_port("127.0.0.1");
    CHECK(port > 0);
    std::thread stub_thread([&] { stub.listen_after_bind(); });

    auto_qb::test::ScopedTempDir temp{"gtm-http-matrix"};
    const fs::path pointer = temp.path() / "pointer";
    const fs::path data = pointer / "data";
    fs::create_directories(data);
    std::ofstream(data / "monitor.token") << "secret-123";
    std::ofstream(pointer / "endpoint.json") << Json{
        {"schema", 1}, {"host", "127.0.0.1"}, {"port", port},
        {"data_dir", data.string()}, {"token_path", (data / "monitor.token").string()}}.dump();
    const std::string dir = pointer.string();

    // probe: 200 可达; 非 200 不可达。
    status = 200;
    body = "{}";
    CHECK(app::probe_endpoint("global_traffic_monitor", 2.0, dir).has_value());
    status = 500;
    CHECK(!app::probe_endpoint("global_traffic_monitor", 2.0, dir).has_value());

    // fetch: 500 -> 不可达。
    status = 500;
    {
        auto r = app::fetch_last_spike_impl("global_traffic_monitor", 2.0, dir);
        CHECK(!r.first);
    }
    // 非法 JSON / 数组 / 非对象 -> 不可达。
    status = 200;
    body = "not-json";
    CHECK(!app::fetch_last_spike_impl("global_traffic_monitor", 2.0, dir).first);
    body = "[1,2]";
    CHECK(!app::fetch_last_spike_impl("global_traffic_monitor", 2.0, dir).first);
    // {} / last_spike 非对象 -> 可达但无 spike。
    body = "{}";
    {
        auto r = app::fetch_last_spike_impl("global_traffic_monitor", 2.0, dir);
        CHECK(r.first);
        CHECK(!r.second.has_value());
    }
    body = "{\"last_spike\":1}";
    {
        auto r = app::fetch_last_spike_impl("global_traffic_monitor", 2.0, dir);
        CHECK(r.first);
        CHECK(!r.second.has_value());
    }
    // 合法 last_spike 对象 -> 可达且带出。
    body = "{\"last_spike\":{\"up_bytes\":1}}";
    {
        auto r = app::fetch_last_spike_impl("global_traffic_monitor", 2.0, dir);
        CHECK(r.first);
        CHECK(r.second.has_value());
        CHECK(r.second->contains("up_bytes"));
    }

    // 响应体超 1MiB 上限(合法 JSON, 与 parse 失败区分): cap 分支拦截, 按不可达处理。
    const std::string pad(app::kMaxBridgeResponseBytes, 'a');
    body = "{\"last_spike\":{\"pad\":\"" + pad + "\"}}";
    CHECK(body.size() > app::kMaxBridgeResponseBytes);
    CHECK(!app::probe_endpoint("global_traffic_monitor", 2.0, dir).has_value());
    {
        auto r = app::fetch_last_spike_impl("global_traffic_monitor", 2.0, dir);
        CHECK(!r.first);
    }

    stub.stop();
    stub_thread.join();

    // 连接被拒/不可达: stub 已关闭, probe/fetch 均判不可达。
    CHECK(!app::probe_endpoint("global_traffic_monitor", 2.0, dir).has_value());
    {
        auto r = app::fetch_last_spike_impl("global_traffic_monitor", 2.0, dir);
        CHECK(!r.first);
    }
}

void test_endpoint_passthrough() {
    AgentHarness h;
    app::BridgeEndpoint ep = sample_ep();
    ep.base_url = "http://127.0.0.1:7777";
    ep.autostart_error = "登记被拒: 端口占用";
    h.probe_ep = ep;
    auto agent = h.build();
    Json s = agent.status(make_cfg("global_traffic_monitor"));
    CHECK_EQ(s["endpoint"].value("base_url", ""), std::string("http://127.0.0.1:7777"));
    CHECK_EQ(s["endpoint"].value("autostart_error", ""), std::string("登记被拒: 端口占用"));
    CHECK_EQ(s.value("autostart_error", ""), std::string("登记被拒: 端口占用"));
}

void test_launcher_throws_non_std() {
    AgentHarness h;
    h.probe_ep.reset();
    h.target = app::LaunchTarget{"/tools/l.cmd", false, "l"};
    h.launcher_throws_int = true;
    auto agent = h.build();
    auto ep = agent.ensure_running(make_cfg("global_traffic_monitor"), true);
    CHECK(!ep.has_value());
    Json s = agent.status(make_cfg("global_traffic_monitor"));
    CHECK_EQ(s.value("state", ""), std::string("launch_failed"));
    CHECK(!s.value("error", "").empty());
}

void test_impl_missing_pointer_unreachable() {
    const std::string missing = "Z:/no/such/pointer/dir";
    CHECK(!app::probe_endpoint("global_traffic_monitor", 1.0, missing).has_value());
    auto r = app::fetch_last_spike_impl("global_traffic_monitor", 1.0, missing);
    CHECK(!r.first);
    CHECK(!r.second.has_value());
}

#ifndef _WIN32
void test_posix_cpp_not_installed_text() {
    AgentHarness h;
    h.probe_ep.reset();
    h.resolver_available = false;
    auto agent = h.build();
    Json s = agent.status(make_cfg("global_traffic_monitor_cpp"));
    CHECK_EQ(s.value("state", ""), std::string("not_installed"));
    CHECK(s.value("error", "").find("gtm-c++ 仅支持 Windows") != std::string::npos);
}
#endif

}  // namespace

int main() {
    test_ensure_running_alive_short_circuit();
    test_disabled_does_not_probe();
    test_window_wait_then_failure_backoff();
    test_not_installed_backoff();
    test_launch_failure_backoff();
    test_status_five_states();
    test_request_relaunch_clears_backoff();
    test_fetch_last_spike_matrix();
    test_port_fetch_last_spike_reachable_matrix();
    test_resolve_launch_target_filesystem();
    test_default_tool_dir_ancestor();
    test_resolve_launch_default_dir();
    test_resolve_claim_priority_default();
    test_real_port_relaunch_guard();
    test_port_relaunch_clears_backoff();
    test_pump_port_chain_relaunch_single_consume();
    test_port_desired_false_clears_relaunch_flag();
    test_steady_window_ten_seconds();
    test_assemble_launch();
    test_recovery_clears_failure();
    test_resolve_launch_fallback();
    test_agent_tick_throttle();
    test_discover_negative_gates();
    test_probe_fetch_http_matrix();
    test_endpoint_passthrough();
    test_launcher_throws_non_std();
    test_impl_missing_pointer_unreachable();
#ifndef _WIN32
    test_posix_cpp_not_installed_text();
#endif
    return auto_qb::test::finish("traffic_source_agent");
}
