#include "test_framework.hpp"

#include <algorithm>
#include <atomic>
#include <functional>
#include <string>
#include <vector>

#include "auto_qb/task_scheduler/task_queue.hpp"

using auto_qb::task_scheduler::Task;
using auto_qb::task_scheduler::TaskQueue;

namespace {

Task make_task(const std::string& name, const std::string& hash, double interval,
               std::function<bool(Task&, bool)> handler) {
    Task t;
    t.kind = "rule";
    t.name = name;
    t.hash = hash;
    t.interval = interval;
    t.handler = std::move(handler);
    return t;
}

const Task* find_task(const TaskQueue& q, const std::string& name) {
    for (const auto& t : q.tasks()) {
        if (t.name == name) return &t;
    }
    return nullptr;
}

}  // namespace

// 对应 Python tests/unit/test_taskqueue.py::test_run_due_max_tasks_one_budget
// max_tasks=1 预算恰好 1；其余到期任务下一 tick 继续；max_tasks=0（缺省）不限。
static void test_max_tasks_one_budget() {
    TaskQueue q;
    std::vector<std::string> ran;
    for (int i = 0; i < 3; ++i) {
        q.add_task(make_task("t" + std::to_string(i), "H" + std::to_string(i), 60,
                             [&](Task& t, bool) { ran.push_back(t.hash); return true; }),
                   0.0);
    }
    CHECK_EQ(q.run_due(0.0, false, 1), 1);
    CHECK_EQ(ran.size(), static_cast<std::size_t>(1));
    CHECK_EQ(q.run_due(0.0, false, 1), 1);
    CHECK_EQ(ran.size(), static_cast<std::size_t>(2));

    // 反向对照：max_tasks=0 不限，一次全执行。
    TaskQueue q2;
    std::vector<std::string> ran2;
    for (int i = 0; i < 3; ++i) {
        q2.add_task(make_task("t" + std::to_string(i), "H" + std::to_string(i), 60,
                              [&](Task& t, bool) { ran2.push_back(t.hash); return true; }),
                    0.0);
    }
    CHECK_EQ(q2.run_due(0.0), 3);
    CHECK_EQ(ran2.size(), static_cast<std::size_t>(3));
}

// 对应 Python test_run_due_requeues_on_true：handler True -> 按 interval 重入队，run_count 累加；
// 未到期不执行，interval 到期再执行。
static void test_requeues_on_true() {
    TaskQueue q;
    std::atomic<int> runs{0};
    q.add_task(make_task("x", "H1", 60, [&](Task&, bool) { ++runs; return true; }), 0.0);
    CHECK_EQ(q.run_due(0.0), 1);
    CHECK_EQ(runs.load(), 1);
    const Task* t = find_task(q, "x");
    CHECK(t != nullptr);
    if (t) CHECK_EQ(t->run_count, 1);
    CHECK_EQ(q.run_due(59.0), 0);
    CHECK_EQ(q.run_due(60.0), 1);
    t = find_task(q, "x");
    CHECK(t != nullptr);
    if (t) CHECK_EQ(t->run_count, 2);
}

// 对应 Python test_run_due_requeue_resets：周期收尾重入队默认重置断点（不携带上一轮断点）。
static void test_requeue_resets() {
    TaskQueue q;
    Task t = make_task("x", "H1", 60, [](Task&, bool) { return true; });
    t.resume_step = 1;
    q.add_task(std::move(t), 0.0, /*keep_progress=*/true);
    CHECK_EQ(q.run_due(0.0), 1);
    const Task* after = find_task(q, "x");
    CHECK(after != nullptr);
    if (after) {
        CHECK(!after->resume_step.has_value());
        CHECK_EQ(after->run_count, 1);
    }
}

// 轮转用例：到期任务数远超预算，连续多个 tick 内全部任务至少执行一次（不饿死）。
static void test_round_robin_covers_all() {
    constexpr int kTasks = 30;
    constexpr int kBudget = 5;
    TaskQueue q;
    std::vector<std::atomic<int>> executed(kTasks);
    for (int i = 0; i < kTasks; ++i) {
        executed[i] = 0;
        q.add_task(make_task("t" + std::to_string(i), "H" + std::to_string(i), 10,
                             [&, i](Task&, bool) { ++executed[i]; return true; }),
                   0.0);
    }
    double now = 0.0;
    int ticks = 0;
    while (q.size() > 0 && ticks < kTasks) {
        q.run_due(now, false, kBudget);
        ++ticks;
        now += 10.0;
    }
    for (int i = 0; i < kTasks; ++i) {
        CHECK(executed[i].load() >= 1);
    }
}

// 重试退避恢复：retry_delay>0 -> next_run=now+delay 并保留断点；退避期内不执行，到期后续跑。
static void test_retry_backoff_keeps_breakpoint() {
    TaskQueue q;
    std::atomic<int> runs{0};
    Task t = make_task("x", "H1", 60, [&](Task& self, bool) {
        ++runs;
        if (self.run_count == 0) {
            // 模拟动作失败进入重试：推迟 30s，保留断点 2。
            self.retry_delay = 30.0;
        }
        return true;
    });
    t.resume_step = 2;
    q.add_task(std::move(t), 0.0, /*keep_progress=*/true);

    CHECK_EQ(q.run_due(0.0), 1);
    const Task* pending = find_task(q, "x");
    CHECK(pending != nullptr);
    if (pending) {
        CHECK_EQ(pending->next_run, 30.0);
        CHECK(pending->resume_step.has_value());
        if (pending->resume_step.has_value()) CHECK_EQ(*pending->resume_step, 2);
    }
    CHECK_EQ(q.run_due(10.0), 0);  // 退避期内未到期
    CHECK_EQ(q.run_due(30.0), 1);
    CHECK_EQ(runs.load(), 2);
}

// handler 抛异常被捕获并视为 True 重入队（主循环不中断）。
static void test_exception_caught_and_requeued() {
    TaskQueue q;
    q.add_task(make_task("x", "H1", 60, [](Task&, bool) -> bool { throw std::runtime_error("boom"); }), 0.0);
    CHECK_EQ(q.run_due(0.0), 1);
    CHECK_EQ(q.size(), static_cast<std::size_t>(1));  // 异常任务重入队
}

// interval 归一化：interval<=0 归一化为 1。
static void test_interval_normalized() {
    TaskQueue q;
    q.add_task(make_task("zero", "H0", 0.0, [](Task&, bool) { return false; }), 0.0);
    q.add_task(make_task("neg", "H1", -5.0, [](Task&, bool) { return false; }), 0.0);
    const Task* zero = find_task(q, "zero");
    const Task* neg = find_task(q, "neg");
    CHECK(zero != nullptr && neg != nullptr);
    if (zero) CHECK_EQ(zero->interval, 1.0);
    if (neg) CHECK_EQ(neg->interval, 1.0);
}

// defer gate：命中本轮不执行、重入堆下一轮再判；放行后执行；让位者不占预算。
static void test_defer_gate_defers_then_resumes() {
    TaskQueue q;
    std::vector<std::string> ran;
    for (int i = 0; i < 3; ++i) {
        q.add_task(make_task("t" + std::to_string(i), "H" + std::to_string(i), 60,
                             [&](Task& t, bool) { ran.push_back(t.hash); return true; }),
                   0.0);
    }
    int gate_hits = 0;
    auto gate = [&](const Task& t) -> std::optional<std::string> {
        if (t.hash == "H0") {
            ++gate_hits;
            return std::string("让位(测试)");
        }
        return std::nullopt;
    };
    // 预算 1：H0 让位不占名额，其余可执行任务照常被取走。
    CHECK_EQ(q.run_due(0.0, false, 1, gate), 1);
    CHECK_EQ(ran.size(), static_cast<std::size_t>(1));
    CHECK_EQ(gate_hits, 1);

    // 第二轮 gate 不再命中：H0 放行；上一轮执行/未执行的任务按 interval 到期后一并执行。
    auto open_gate = [](const Task&) -> std::optional<std::string> { return std::nullopt; };
    CHECK_EQ(q.run_due(60.0, false, 3, open_gate), 3);
    for (const auto& h : {"H0", "H1", "H2"}) {
        CHECK(std::find(ran.begin(), ran.end(), std::string(h)) != ran.end());
    }
}

// 对应 Python test_run_due_dies_on_false：handler False = FINISHED，出队消亡，后续 tick 不再执行。
static void test_dies_on_false() {
    TaskQueue q;
    std::atomic<int> runs{0};
    q.add_task(make_task("x", "H1", 60, [&](Task&, bool) { ++runs; return false; }), 0.0);
    CHECK_EQ(q.size(), static_cast<std::size_t>(1));
    CHECK_EQ(q.run_due(0.0), 1);
    CHECK_EQ(runs.load(), 1);
    CHECK_EQ(q.size(), static_cast<std::size_t>(0));  // 消亡，不再入队
    CHECK_EQ(q.run_due(60.0), 0);  // 后续 tick 不再执行
    CHECK_EQ(runs.load(), 1);
}

// 对应 Python test_run_due_passes_dry_run_to_handler：dry_run 实参透传给 handler。
static void test_dry_run_passed_to_handler() {
    TaskQueue q;
    std::vector<bool> seen;
    q.add_task(make_task("x", "H1", 60, [&](Task&, bool dry) { seen.push_back(dry); return true; }), 0.0);
    q.run_due(0.0, /*dry_run=*/true);
    CHECK_EQ(seen.size(), static_cast<std::size_t>(1));
    if (!seen.empty()) CHECK(seen.front());
    q.run_due(60.0, /*dry_run=*/false);
    CHECK_EQ(seen.size(), static_cast<std::size_t>(2));
    if (seen.size() >= 2) CHECK(!seen.back());
}

// remove_for_hash：按身份摘除堆内任务，其余任务保留；摘除后剩余任务仍可到期执行。
static void test_remove_for_hash() {
    TaskQueue q;
    q.add_task(make_task("a", "H1", 60, [](Task&, bool) { return true; }), 0.0);
    q.add_task(make_task("b", "H2", 60, [](Task&, bool) { return true; }), 0.0);
    CHECK_EQ(q.size(), static_cast<std::size_t>(2));
    q.remove_for_hash("H1");
    CHECK_EQ(q.size(), static_cast<std::size_t>(1));
    CHECK(find_task(q, "b") != nullptr);
    CHECK(find_task(q, "a") == nullptr);
    CHECK_EQ(q.run_due(0.0), 1);  // 剩余任务到期照常执行
    CHECK_EQ(q.size(), static_cast<std::size_t>(1));
}

// reschedule_retry：按 name+hash 把堆内任务改到退避排期，断点/attempt 落定、retry_delay 清零，
// 其他身份任务不受影响；退避期内不执行，到期后续跑。
static void test_reschedule_retry_reorders_only_target() {
    TaskQueue q;
    std::vector<std::string> ran;
    q.add_task(make_task("a", "H1", 60, [&](Task& t, bool) { ran.push_back(t.hash); return true; }), 0.0);
    q.add_task(make_task("b", "H2", 60, [&](Task& t, bool) { ran.push_back(t.hash); return true; }), 0.0);

    q.reschedule_retry("a", "H1", 30.0, /*resume_step=*/2, /*attempt=*/1, /*now=*/0.0);

    const Task* a = nullptr;
    const Task* b = nullptr;
    for (const auto& t : q.tasks()) {
        if (t.name == "a") a = &t;
        if (t.name == "b") b = &t;
    }
    CHECK(a != nullptr && b != nullptr);
    if (a) {
        CHECK_EQ(a->next_run, 30.0);
        CHECK(a->resume_step.has_value());
        if (a->resume_step.has_value()) CHECK_EQ(*a->resume_step, 2);
        CHECK_EQ(a->attempt, 1);
        CHECK_EQ(a->retry_delay, 0.0);
    }
    if (b) CHECK_EQ(b->next_run, 0.0);

    CHECK_EQ(q.run_due(0.0), 1);  // 仅 b 到期执行，a 退避中
    CHECK_EQ(ran.size(), static_cast<std::size_t>(1));
    if (!ran.empty()) CHECK_EQ(ran.front(), std::string("H2"));
    CHECK_EQ(q.run_due(30.0), 1);
    CHECK_EQ(ran.size(), static_cast<std::size_t>(2));
}

// 同 next_run 按入队序号 FIFO 派发，不按任务名/哈希排序。
static void test_equal_due_fifo_by_seq() {
    TaskQueue q;
    std::vector<std::string> ran;
    for (int i = 0; i < 5; ++i) {
        q.add_task(make_task("t" + std::to_string(i), "H" + std::to_string(i), 60,
                             [&](Task& t, bool) { ran.push_back(t.hash); return true; }), 0.0);
    }
    CHECK_EQ(q.run_due(0.0), 5);
    CHECK_EQ(ran.size(), static_cast<std::size_t>(5));
    for (int i = 0; i < 5; ++i) CHECK_EQ(ran[static_cast<std::size_t>(i)], "H" + std::to_string(i));
}

int main() {
    test_max_tasks_one_budget();
    test_requeues_on_true();
    test_requeue_resets();
    test_round_robin_covers_all();
    test_retry_backoff_keeps_breakpoint();
    test_exception_caught_and_requeued();
    test_interval_normalized();
    test_defer_gate_defers_then_resumes();
    test_dies_on_false();
    test_dry_run_passed_to_handler();
    test_remove_for_hash();
    test_reschedule_retry_reorders_only_target();
    test_equal_due_fifo_by_seq();
    return auto_qb::test::finish("task_queue");
}
