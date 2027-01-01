#include <string>
#include <vector>

#include "auto_qb/contracts/expr.hpp"
#include "test_framework.hpp"

using auto_qb::contracts::expr::CallResolver;
using auto_qb::contracts::expr::ExprValue;
using auto_qb::contracts::expr::NameResolver;
using auto_qb::contracts::expr::compile_expr;
using auto_qb::contracts::expr::evaluate_expr;
using auto_qb::contracts::expr::func_return_type;
using auto_qb::contracts::expr::gated_names;
using auto_qb::contracts::expr::name_static_type;

namespace {

bool eval_text(const std::string& text, ExprValue& out, std::string& error) {
    const auto program = compile_expr(text, error);
    if (!program) return false;
    NameResolver names = [](const std::string& name, ExprValue& value, std::string& err) -> bool {
        if (name == "sys.upload_today") {
            err = "数据源不可用: sys.upload_today";
            return false;
        }
        if (name == "sys.torrent_count") {
            value = ExprValue::make_num(1.0);
            return true;
        }
        if (name == "tor.tags") {
            value = ExprValue::make_string_list({"HR", "keep"});
            return true;
        }
        if (name == "tracker.name") {
            value = ExprValue::make_str("siteA");
            return true;
        }
        err = "未知取值 '" + name + "'";
        return false;
    };
    CallResolver calls = [](const std::string&, const std::vector<ExprValue>&, ExprValue&,
                            std::string& err) -> bool {
        err = "未知函数";
        return false;
    };
    return evaluate_expr(*program, names, calls, out, error);
}

}  // namespace

int main() {
    std::string err;
    ExprValue out;

    // 静态类型表与门控查询
    CHECK_EQ(name_static_type("tor.ratio").value_or(""), std::string("num"));
    CHECK_EQ(name_static_type("tor.share_limits_mode").has_value(), false);
    CHECK_EQ(func_return_type("freespace").value_or(""), std::string("num"));
    const auto gated = compile_expr("(sys.upload_today > 1GiB) or (sys.torrent_count == 1)", err);
    CHECK(gated.has_value());
    if (gated) CHECK_EQ(gated_names(*gated).size(), std::size_t(1));

    // hh:mm：一位小时与两位小时同 Python parse_hm；越界拒绝
    CHECK(eval_text("((1:00 == 60) and (9:30 == 570)) and (23:59 == 1439)", out, err));
    CHECK(out.boolean);
    CHECK(!compile_expr("(25:00 == 100)", err).has_value());

    // 单位白名单逐字对齐 Python parse_speed / parse_fsize / parse_time
    CHECK(eval_text("((1B == 1) and (1B/s == 1)) and ((1KiB == 1024) and (2GiB == 2147483648))",
                    out, err));
    CHECK(out.boolean);
    CHECK(eval_text("((1H == 3600) and (1M == 60)) and ((1S == 1) and (1D == 86400))", out, err));
    CHECK(out.boolean);
    CHECK(eval_text("(1MiB/s == 1048576)", out, err));
    CHECK(out.boolean);
    CHECK(!compile_expr("(10GB == 1)", err).has_value());   // 十进制单位拒绝
    CHECK(!compile_expr("(1TiB/s == 1)", err).has_value()); // Python parse_speed 不接受 TiB/s

    // 语法：一层一运算符 / 嵌套上限 / 非布尔结果 / 静态类型
    CHECK(!compile_expr("(1 < 2 < 3)", err).has_value());
    CHECK(!compile_expr("tor.ratio + 1.0", err).has_value());
    CHECK(!compile_expr("tor.ratio > \"1\"", err).has_value());
    CHECK(!compile_expr("bogus(1) == 1", err).has_value());
    CHECK(!compile_expr("(sys.torrent_count + 1) == ", err).has_value());
    std::string deep = "1";
    for (int i = 0; i < 70; ++i) deep = "(" + deep + " + 1)";
    CHECK(!compile_expr(deep + " == 1", err).has_value());
    CHECK(!compile_expr(std::string(5000, '1') + " == 1", err).has_value());

    // 求值：短路 / 除零 / 负模 / 带类型列表 / 正则编译期校验 / 控制字符转义
    CHECK(eval_text("false and (sys.upload_today > 1)", out, err));
    CHECK(!out.boolean);
    CHECK(!eval_text("(1 / 0) == 1", out, err));
    CHECK(eval_text("(-7 % 3) == 2", out, err));
    CHECK(out.boolean);
    CHECK(eval_text("(1 in [1, true, \"a\"]) and (\"HR\" in tor.tags)", out, err));
    CHECK(out.boolean);
    CHECK(eval_text("([1, 2] == [2, 1]) and (tracker.name ~ \"regex:[a-z]A\")", out, err));
    CHECK(out.boolean);
    CHECK(!compile_expr("(tor.name ~ \"regex:[\")", err).has_value());
    CHECK(!compile_expr("(1 == 1)\x01", err).has_value());
    CHECK(err.find("\\x01") != std::string::npos);

    return auto_qb::test::finish("expr");
}
