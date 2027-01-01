#include "test_framework.hpp"

#include <chrono>
#include <memory>
#include <set>
#include <string>
#include <vector>

#include "auto_qb/contracts/ports.hpp"
#include "recording_writes.hpp"

namespace {

using auto_qb::contracts::GlobalSpeedWriteRequest;
using auto_qb::contracts::TorrentId;
using auto_qb::contracts::WriteActionsPort;
using auto_qb::contracts::WriteReceipt;

// 记录每个端口方法是否被装饰器转发到 base。若装饰器漏覆写某非纯虚方法, 虚调用会落到端口
// 默认体(unsupported), base 不会被记录 —— 这条用例据此钉死转发不漏。
class RecordingBase final : public WriteActionsPort {
public:
    std::set<std::string> calls;
    bool fail_pause_resume = false;

    WriteReceipt add_tags(const std::vector<TorrentId>& h, const std::vector<std::string>&,
                          bool) override {
        calls.insert("add_tags"); return {"ok", "add_tags", ""};
    }
    WriteReceipt remove_tags(const std::vector<TorrentId>& h, const std::vector<std::string>&,
                             bool) override {
        calls.insert("remove_tags"); return {"ok", "remove_tags", ""};
    }
    WriteReceipt delete_tags(const std::vector<std::string>&, bool) override {
        calls.insert("delete_tags"); return {"ok", "delete_tags", ""};
    }
    WriteReceipt create_category(const std::string&, bool) override {
        calls.insert("create_category"); return {"ok", "create_category", ""};
    }
    WriteReceipt set_category(const std::vector<TorrentId>&, const std::string&,
                              bool) override {
        calls.insert("set_category"); return {"ok", "set_category", ""};
    }
    WriteReceipt pause_torrents(const std::vector<TorrentId>&, bool) override {
        calls.insert("pause_torrents");
        return fail_pause_resume ? WriteReceipt{"error", "pause_torrents", "qb 500"}
                                 : WriteReceipt{"ok", "pause_torrents", ""};
    }
    WriteReceipt resume_torrents(const std::vector<TorrentId>&, bool) override {
        calls.insert("resume_torrents");
        return fail_pause_resume ? WriteReceipt{"error", "resume_torrents", "qb 500"}
                                 : WriteReceipt{"ok", "resume_torrents", ""};
    }
    WriteReceipt set_location(const std::vector<TorrentId>&, const std::string&,
                              bool) override {
        calls.insert("set_location"); return {"ok", "set_location", ""};
    }
    WriteReceipt delete_torrents(const std::vector<TorrentId>&, bool, bool) override {
        calls.insert("delete_torrents"); return {"ok", "delete_torrents", ""};
    }
    WriteReceipt reannounce_torrents(const std::vector<TorrentId>&, bool) override {
        calls.insert("reannounce_torrents"); return {"ok", "reannounce_torrents", ""};
    }
    WriteReceipt set_upload_limit(const std::vector<TorrentId>&, int, bool) override {
        calls.insert("set_upload_limit"); return {"ok", "set_upload_limit", ""};
    }
    WriteReceipt set_download_limit(const std::vector<TorrentId>&, int, bool) override {
        calls.insert("set_download_limit"); return {"ok", "set_download_limit", ""};
    }
    WriteReceipt set_global_speed_limits(const GlobalSpeedWriteRequest&, bool) override {
        calls.insert("set_global_speed_limits"); return {"ok", "set_global_speed_limits", ""};
    }
};

void test_decorator_forwards_all_port_methods() {
    RecordingBase base;
    auto_qb::app::OwnWritePending pending;
    auto_qb::app::RecordingWrites decorator(base, pending);

    const std::vector<TorrentId> h{"h1"};
    GlobalSpeedWriteRequest global;
    global.upload_kib_per_second = 100;
    global.download_kib_per_second = std::nullopt;

    // 纯虚 9 条 + 非纯虚 4 条, 逐条经装饰器调用。
    const auto r_add = decorator.add_tags(h, {"t"}, false);
    const auto r_remove = decorator.remove_tags(h, {"t"}, false);
    const auto r_del_tags = decorator.delete_tags({"t"}, false);
    const auto r_create = decorator.create_category("Cat", false);
    const auto r_set_cat = decorator.set_category(h, "Cat", false);
    const auto r_pause = decorator.pause_torrents(h, false);
    const auto r_resume = decorator.resume_torrents(h, false);
    const auto r_location = decorator.set_location(h, "/data", false);
    const auto r_delete = decorator.delete_torrents(h, false, false);
    const auto r_reannounce = decorator.reannounce_torrents(h, false);
    const auto r_up = decorator.set_upload_limit(h, 1234, false);
    const auto r_down = decorator.set_download_limit(h, 2345, false);
    const auto r_global = decorator.set_global_speed_limits(global, false);

    // 13 条端口方法必须全部落到 base; 漏覆写的方法会落到端口默认体(unsupported), base 不记录。
    CHECK(base.calls.count("add_tags") == 1);
    CHECK(base.calls.count("remove_tags") == 1);
    CHECK(base.calls.count("delete_tags") == 1);
    CHECK(base.calls.count("create_category") == 1);
    CHECK(base.calls.count("set_category") == 1);
    CHECK(base.calls.count("pause_torrents") == 1);
    CHECK(base.calls.count("resume_torrents") == 1);
    CHECK(base.calls.count("set_location") == 1);
    CHECK(base.calls.count("delete_torrents") == 1);
    CHECK(base.calls.count("reannounce_torrents") == 1);
    CHECK(base.calls.count("set_upload_limit") == 1);
    CHECK(base.calls.count("set_download_limit") == 1);
    CHECK(base.calls.count("set_global_speed_limits") == 1);

    // 回执 status/action 原样透传, 不被装饰器改写。
    CHECK_EQ(r_pause.status, std::string("ok"));
    CHECK_EQ(r_add.action, std::string("add_tags"));
    CHECK_EQ(r_remove.action, std::string("remove_tags"));
    CHECK_EQ(r_del_tags.action, std::string("delete_tags"));
    CHECK_EQ(r_create.action, std::string("create_category"));
    CHECK_EQ(r_set_cat.action, std::string("set_category"));
    CHECK_EQ(r_pause.action, std::string("pause_torrents"));
    CHECK_EQ(r_resume.action, std::string("resume_torrents"));
    CHECK_EQ(r_location.action, std::string("set_location"));
    CHECK_EQ(r_delete.action, std::string("delete_torrents"));
    CHECK_EQ(r_reannounce.action, std::string("reannounce_torrents"));
    CHECK_EQ(r_up.action, std::string("set_upload_limit"));
    CHECK_EQ(r_down.action, std::string("set_download_limit"));
    CHECK_EQ(r_global.action, std::string("set_global_speed_limits"));

    // 自有写登记: 停/起进 TTL 登记表; 其余写动作不登记, 空 hash 不登记。
    CHECK(pending.is_pending("h1"));  // 最后一次登记来自 resume_torrents
    decorator.add_tags({"h2"}, {"t"}, false);
    CHECK(!pending.is_pending("h2"));
    decorator.pause_torrents({""}, false);
    CHECK(!pending.is_pending(""));

    // TTL 过期: 注入时钟, 超 10s 后惰性逐出, 不再判待回流。
    auto_qb::app::OwnWritePending ttl;
    auto now = std::make_shared<std::chrono::steady_clock::time_point>(std::chrono::steady_clock::now());
    ttl.set_clock([now] { return *now; });
    ttl.note({"h9"});
    CHECK(ttl.is_pending("h9"));
    *now += std::chrono::seconds(11);
    CHECK(!ttl.is_pending("h9"));
}

// 失败回执: base 返回 error 时装饰器不得登记 own-write, 避免失败写留下陈旧待回流条目。
void test_decorator_skip_note_on_error() {
    RecordingBase base;
    base.fail_pause_resume = true;
    auto_qb::app::OwnWritePending pending;
    auto_qb::app::RecordingWrites decorator(base, pending);

    const auto rp = decorator.pause_torrents({"h1"}, false);
    const auto rr = decorator.resume_torrents({"h1"}, false);
    CHECK_EQ(rp.status, std::string("error"));
    CHECK_EQ(rr.status, std::string("error"));
    CHECK(!pending.is_pending("h1"));
}

}  // namespace

int main() {
    test_decorator_forwards_all_port_methods();
    test_decorator_skip_note_on_error();
    return auto_qb::test::failures() == 0 ? 0 : 1;
}
