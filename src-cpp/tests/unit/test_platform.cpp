#include "test_framework.hpp"

#include <httplib.h>

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <filesystem>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/contracts/error_event_ring.hpp"
#include "auto_qb/platform/event_loop.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/platform/http_client.hpp"
#include "auto_qb/platform/io_pool.hpp"
#include "auto_qb/platform/logging.hpp"
#include "auto_qb/platform/yaml.hpp"

#ifndef _WIN32
#include <sys/stat.h>
#endif

int main() {
    using namespace std::chrono_literals;
    {
        auto_qb::platform::EventLoop loop;
        std::vector<int> order;
        loop.post([&] { order.push_back(1); });
        loop.schedule_after(10ms, [&] { order.push_back(3); });
        loop.schedule_after(5ms, [&] { order.push_back(2); });
        loop.schedule_after(20ms, [&] { loop.stop(); });
        loop.run();
        CHECK_EQ(order.size(), static_cast<std::size_t>(3));
        if (order.size() == 3) {
            CHECK_EQ(order[0], 1);
            CHECK_EQ(order[1], 2);
            CHECK_EQ(order[2], 3);
        }
    }
    {
        // stop() discards queued future tasks; they must not run afterwards.
        auto_qb::platform::EventLoop loop;
        std::atomic<int> ran{0};
        loop.schedule_after(120ms, [&] { ++ran; });
        loop.schedule_after(10ms, [&] { loop.stop(); });
        loop.run();
        std::this_thread::sleep_for(180ms);
        CHECK_EQ(ran.load(), 0);
    }
    {
        // Multi-thread post + explicit schedule_at ordering.
        auto_qb::platform::EventLoop loop;
        std::mutex mu;
        std::vector<int> order;
        auto worker = [&](int base) {
            for (int i = 0; i < 20; ++i) {
                loop.post([&, base, i] {
                    std::lock_guard<std::mutex> lock(mu);
                    order.push_back(base + i);
                });
            }
        };
        std::thread t1(worker, 0);
        std::thread t2(worker, 100);
        t1.join();
        t2.join();
        loop.schedule_at(std::chrono::steady_clock::now() + 30ms, [&] { loop.stop(); });
        loop.run();
        CHECK_EQ(order.size(), static_cast<std::size_t>(40));
    }

    {
        auto_qb::platform::IoPool pool(2, 4);
        CHECK_EQ(pool.thread_count(), static_cast<std::size_t>(2));
        std::atomic<int> running{0};
        std::atomic<int> max_running{0};
        std::atomic<int> completed{0};
        for (int i = 0; i < 4; ++i) {
            const bool accepted = pool.submit([&] {
                const int now = ++running;
                int expected = max_running.load();
                while (now > expected && !max_running.compare_exchange_weak(expected, now)) {}
                std::this_thread::sleep_for(5ms);
                --running;
                ++completed;
            });
            CHECK(accepted);
        }
        pool.shutdown();
        CHECK_EQ(completed.load(), 4);
        CHECK(max_running.load() <= 2);
        CHECK(!pool.submit([] {}));
    }
    {
        // Bounded queue rejection and exception isolation.
        auto_qb::platform::IoPool pool(1, 1);
        std::mutex mu;
        std::condition_variable cv;
        bool started = false;
        bool release = false;
        CHECK(pool.submit([&] {
            std::unique_lock<std::mutex> lock(mu);
            started = true;
            cv.notify_all();
            cv.wait(lock, [&] { return release; });
        }));
        {
            std::unique_lock<std::mutex> lock(mu);
            cv.wait(lock, [&] { return started; });
        }
        CHECK(pool.submit([] {}));
        CHECK(!pool.submit([] {}));
        {
            std::lock_guard<std::mutex> lock(mu);
            release = true;
            cv.notify_all();
        }
        pool.shutdown();
        CHECK(!pool.submit([] {}));

        auto_qb::platform::IoPool exceptions(1, 4);
        std::atomic<int> after_throw{0};
        CHECK(exceptions.submit([] { throw std::runtime_error("boom"); }));
        CHECK(exceptions.submit([&] { ++after_throw; }));
        exceptions.shutdown();
        CHECK_EQ(after_throw.load(), 1);
    }

    const auto base = std::filesystem::temp_directory_path() / "auto_qb_test_platform";
    std::error_code ec;
    std::filesystem::remove_all(base, ec);
    const auto path = base / "atomic.txt";
    auto_qb::platform::atomic_write_file(path, "hello-atomic");
    CHECK_EQ(auto_qb::platform::read_text_file(path), std::string("hello-atomic"));
    auto_qb::platform::atomic_write_file(path, "second");
    CHECK_EQ(auto_qb::platform::read_text_file(path), std::string("second"));
#ifndef _WIN32
    struct stat st {};
    CHECK_EQ(::stat(path.c_str(), &st), 0);
    CHECK_EQ(static_cast<int>(st.st_mode & 0777), 0600);
    CHECK_EQ(::stat(base.c_str(), &st), 0);
    CHECK_EQ(static_cast<int>(st.st_mode & 0777), 0700);

    // F22: existing directories passed by atomic_write_file must not be chmod-ed.
    const auto existing = base / "pre-existing-dir";
    std::filesystem::create_directories(existing);
    ::chmod(existing.c_str(), 0755);
    auto_qb::platform::ensure_directory(existing);
    CHECK_EQ(::stat(existing.c_str(), &st), 0);
    CHECK_EQ(static_cast<int>(st.st_mode & 0777), 0755);
    auto_qb::platform::atomic_write_file(existing / "nested.txt", "keep-parent-mode");
    CHECK_EQ(::stat(existing.c_str(), &st), 0);
    CHECK_EQ(static_cast<int>(st.st_mode & 0777), 0755);
    CHECK_EQ(auto_qb::platform::read_text_file(existing / "nested.txt"), std::string("keep-parent-mode"));

    // Failure path (target is a directory) must throw and not leave temp files behind.
    const auto target_dir = base / "target-dir";
    auto_qb::platform::ensure_directory(target_dir);
    bool threw = false;
    try {
        auto_qb::platform::atomic_write_file(target_dir, "no");
    } catch (const std::exception&) {
        threw = true;
    }
    CHECK(threw);
    std::size_t leftovers = 0;
    for (const auto& entry : std::filesystem::directory_iterator(base)) {
        if (entry.path().filename().string().find(".tmp.") != std::string::npos) ++leftovers;
    }
    CHECK_EQ(leftovers, static_cast<std::size_t>(0));
#endif

    CHECK_EQ(auto_qb::platform::parse_yaml_string("a: 1\nb:\n  - x\n  - y\n").at("b").size(),
             static_cast<std::size_t>(2));
    {
        const auto null_yaml = auto_qb::platform::parse_yaml_string(
            "null_value: null\n"
            "tilde_value: ~\n"
            "empty_value:\n"
            "quoted_null: \"null\"\n");
        CHECK(null_yaml.at("null_value").is_null());
        CHECK(null_yaml.at("tilde_value").is_null());
        CHECK(null_yaml.at("empty_value").is_null());
        CHECK(null_yaml.at("quoted_null").is_string());
        CHECK_EQ(null_yaml.at("quoted_null").get<std::string>(),
                 std::string("null"));
    }
    auto_qb::platform::parse_yaml_string("\n# comment only\n");
    bool bad_yaml = false;
    try {
        auto_qb::platform::parse_yaml_string("a: [unterminated\n");
    } catch (const std::exception&) {
        bad_yaml = true;
    }
    CHECK(bad_yaml);
    bool missing_yaml = false;
    try {
        auto_qb::platform::parse_yaml_file((base / "missing.yml").string());
    } catch (const std::exception&) {
        missing_yaml = true;
    }
    CHECK(missing_yaml);

    {
        auto_qb::contracts::ErrorEventRing ring(3, [] { return 12.5; });
        for (int i = 1; i <= 5; ++i) {
            ring.append("ERROR", "title", "detail " + std::to_string(i), "src");
        }
        CHECK_EQ(ring.size(), static_cast<std::size_t>(3));
        CHECK_EQ(ring.last_seq(), static_cast<std::uint64_t>(5));
        auto [all, last] = ring.since(0);
        CHECK_EQ(all.size(), static_cast<std::size_t>(3));
        CHECK_EQ(last, static_cast<std::uint64_t>(5));
        CHECK_EQ(all.front().seq, static_cast<std::uint64_t>(3));
        CHECK_EQ(all.back().seq, static_cast<std::uint64_t>(5));
        auto [incremental, incremental_last] = ring.since(4);
        CHECK_EQ(incremental.size(), static_cast<std::size_t>(1));
        CHECK_EQ(incremental.front().seq, static_cast<std::uint64_t>(5));
        CHECK_EQ(incremental_last, static_cast<std::uint64_t>(5));
        CHECK(ring.latest(2).front().seq == 4);

        const std::string sanitized =
            auto_qb::contracts::ErrorEventRing::sanitize(
                "login https://u:p@host/p?token=secret123 "
                "password=hunter2 Authorization: Bearer abc.def");
        CHECK(sanitized.find("secret123") == std::string::npos);
        CHECK(sanitized.find("hunter2") == std::string::npos);
        CHECK(sanitized.find("abc.def") == std::string::npos);
        CHECK(sanitized.find("u:p@") == std::string::npos);
        CHECK(sanitized.find("***") != std::string::npos);

        CHECK_EQ(
            auto_qb::contracts::ErrorEventRing::compact("中文　测试", 10),
            std::string("中文 测试"));
        CHECK_EQ(
            auto_qb::contracts::ErrorEventRing::compact("中文测试", 2),
            std::string("中文"));
        CHECK_EQ(
            auto_qb::contracts::ErrorEventRing::compact("😀x", 1),
            std::string("😀"));
        CHECK_EQ(
            auto_qb::contracts::ErrorEventRing::compact("a  b\nc", 10),
            std::string("a b c"));

        auto_qb::contracts::ErrorEventRing concurrent(50);
        std::vector<std::thread> workers;
        for (int t = 0; t < 8; ++t) {
            workers.emplace_back([&concurrent] {
                for (int i = 0; i < 100; ++i) {
                    concurrent.append("ERROR", "t", "d", "src");
                }
            });
        }
        for (auto& thread : workers) thread.join();
        CHECK_EQ(concurrent.last_seq(), static_cast<std::uint64_t>(800));
        CHECK_EQ(concurrent.size(), static_cast<std::size_t>(50));
        auto [races, race_last] = concurrent.since(0);
        CHECK_EQ(races.size(), static_cast<std::size_t>(50));
        CHECK_EQ(race_last, static_cast<std::uint64_t>(800));
    }

    {
        auto ring = std::make_shared<auto_qb::contracts::ErrorEventRing>(10);
        auto_qb::platform::init_logging("warn", ring);
        auto_qb::platform::log_error(
            "web failure password=log-secret-456 token=tok_abc");
        CHECK_EQ(ring->size(), static_cast<std::size_t>(1));
        const auto events = ring->latest(1);
        CHECK_EQ(events.front().title, std::string("auto_qb"));
        CHECK(events.front().detail.find("web failure") !=
              std::string::npos);
        CHECK(events.front().detail.find("log-secret-456") ==
              std::string::npos);
        CHECK(events.front().detail.find("tok_abc") == std::string::npos);
        CHECK(events.front().detail.find("***") != std::string::npos);
        auto_qb::platform::init_logging("info", nullptr);
    }

    {
        // 批次 3 (C3)：线程局部长连接客户端按 base_url 分桶复用。
        httplib::Server server_a;
        server_a.Get("/ping", [](const httplib::Request&, httplib::Response& res) {
            res.set_content("pong", "text/plain");
        });
        const int port_a = server_a.bind_to_any_port("127.0.0.1");
        std::thread thread_a([&] { server_a.listen_after_bind(); });

        httplib::Server server_b;
        server_b.Get("/ping", [](const httplib::Request&, httplib::Response& res) {
            res.set_content("pong", "text/plain");
        });
        const int port_b = server_b.bind_to_any_port("127.0.0.1");
        std::thread thread_b([&] { server_b.listen_after_bind(); });

        const std::string url_a = "http://127.0.0.1:" + std::to_string(port_a);
        const std::string url_b = "http://127.0.0.1:" + std::to_string(port_b);
        const int before = auto_qb::platform::HttpClient::client_creation_count();

        // 不同 base_url 各建一个客户端。
        auto_qb::platform::HttpClient http_a(url_a);
        const auto ra1 = http_a.get("/ping");
        CHECK_EQ(ra1.status, 200);
        auto_qb::platform::HttpClient http_b(url_b);
        const auto rb1 = http_b.get("/ping");
        CHECK_EQ(rb1.status, 200);
        CHECK_EQ(auto_qb::platform::HttpClient::client_creation_count() - before, 2);

        // 同一 base_url 第二次请求复用客户端（不新增）。
        const auto ra2 = http_a.get("/ping");
        CHECK_EQ(ra2.status, 200);
        CHECK_EQ(auto_qb::platform::HttpClient::client_creation_count() - before, 2);

        // 同一 base_url 第二个 HttpClient 实例复用线程局部缓存（不新增）。
        auto_qb::platform::HttpClient http_a2(url_a);
        const auto ra3 = http_a2.get("/ping");
        CHECK_EQ(ra3.status, 200);
        CHECK_EQ(auto_qb::platform::HttpClient::client_creation_count() - before, 2);

        server_a.stop();
        server_b.stop();
        thread_a.join();
        thread_b.join();
    }

    auto_qb::platform::init_logging("info");
    auto_qb::platform::init_logging("info");
    std::filesystem::remove_all(base, ec);
    return auto_qb::test::finish("platform");
}