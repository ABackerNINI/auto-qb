#pragma once

// C++ 规则条件表达式引擎（对齐 Python src/auto_qb/rules/expr/ 的词法/语法/静态校验/求值口径）。
//
// 语法遵循「一层一个运算符」：同一括号层最多出现一个运算符（含 not / 一元正负），
// 括号是唯一分层手段。因此无需优先级表，与 Python parser.py 完全一致。
// config_runtime 用 compile_expr 做加载期静态校验；rules 用 compile_expr + evaluate_expr
// 做运行期求值（名字与函数的取值由调用方以回调注入，保持本模块纯计算、无 I/O）。

#include <functional>
#include <memory>
#include <optional>
#include <string>
#include <vector>

namespace auto_qb::contracts::expr {

struct ExprValue {
    enum class Kind { Num, Bool, Str, List };
    Kind kind = Kind::Num;
    double num = 0.0;
    bool boolean = false;
    std::string str;
    std::vector<ExprValue> list;

    static ExprValue make_num(double value) {
        ExprValue v;
        v.kind = Kind::Num;
        v.num = value;
        return v;
    }
    static ExprValue make_bool(bool value) {
        ExprValue v;
        v.kind = Kind::Bool;
        v.boolean = value;
        return v;
    }
    static ExprValue make_str(std::string value) {
        ExprValue v;
        v.kind = Kind::Str;
        v.str = std::move(value);
        return v;
    }
    static ExprValue make_list(std::vector<ExprValue> value) {
        ExprValue v;
        v.kind = Kind::List;
        v.list = std::move(value);
        return v;
    }
    static ExprValue make_string_list(const std::vector<std::string>& values) {
        std::vector<ExprValue> items;
        items.reserve(values.size());
        for (const auto& value : values) items.push_back(make_str(value));
        return make_list(std::move(items));
    }
    [[nodiscard]] const char* type_name() const {
        switch (kind) {
            case Kind::Num: return "num";
            case Kind::Bool: return "bool";
            case Kind::Str: return "str";
            case Kind::List: return "list";
        }
        return "any";
    }
};

struct ExprNode {
    enum class Type { Lit, Name, Call, ListLit, Unary, Binary };
    Type type = Type::Lit;
    ExprValue literal;  // Lit
    std::string text;   // Name / Call / 运算符
    std::vector<std::shared_ptr<const ExprNode>> children;
};

struct ExprProgram {
    std::string text;
    std::shared_ptr<const ExprNode> root;
};

// 编译期校验：词法 + 一层一运算符语法 + 字面量类型 + 名字/函数/参数/类型静态校验 + 顶层 bool。
// 与 Python compile_expr + validate 同口径；失败返回 nullopt 并填 error。
// 配置来源文本进入校验错误 / 规则 trace 前的单点净化: 控制字符 \x 转义 + 长度截断。
std::string sanitize_text(const std::string& raw);

std::optional<ExprProgram> compile_expr(const std::string& text, std::string& error);

// 数据源门控：返回 AST 中用到的 GATED_NAMES（需配置流量数据源的名字）。
std::vector<std::string> gated_names(const ExprProgram& program);

// 名字/函数的静态类型查询（供测试与取值面对照）。
std::optional<std::string> name_static_type(const std::string& name);
std::optional<std::string> func_return_type(const std::string& name);

using NameResolver = std::function<bool(const std::string&, ExprValue&, std::string&)>;
using CallResolver = std::function<bool(const std::string&, const std::vector<ExprValue>&,
                                        ExprValue&, std::string&)>;

// 纯读取求值：and/or 短路，出错即返回 false + error（绝不静默降级成假值）。
bool evaluate_expr(const ExprProgram& program, const NameResolver& resolve_name,
                   const CallResolver& resolve_call, ExprValue& out, std::string& error);

}  // namespace auto_qb::contracts::expr
