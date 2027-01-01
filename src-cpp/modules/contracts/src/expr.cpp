#include "auto_qb/contracts/expr.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <map>
#include <set>
#include <sstream>

#include "auto_qb/contracts/rule_parsing.hpp"

namespace auto_qb::contracts::expr {
namespace {

namespace rp = auto_qb::contracts::rule_parsing;

using Type = ExprValue::Kind;
using Node = ExprNode;
using NodePtr = std::shared_ptr<const Node>;

constexpr int kMaxDepth = 64;
constexpr std::size_t kMaxExprLength = 4096;
constexpr std::size_t kMaxErrorLength = 240;

// 配置来源文本不得逐字带控制字符进入校验错误 / trace（日志注入面）。
std::string sanitize_text_impl(const std::string& raw) {
    std::string out;
    for (char c : raw) {
        const auto u = static_cast<unsigned char>(c);
        if (u < 0x20 || u == 0x7f) {
            out += "\\x";
            static const char* kHex = "0123456789abcdef";
            out.push_back(kHex[u >> 4]);
            out.push_back(kHex[u & 0x0f]);
        } else {
            out.push_back(c);
        }
        if (out.size() >= kMaxErrorLength) break;
    }
    if (raw.size() > kMaxErrorLength) out += "...";
    return out;
}

std::string type_label(const std::string& type) {
    static const std::map<std::string, std::string> kLabels = {
        {"num", "数值"}, {"bool", "布尔"}, {"str", "字符串"}, {"list", "列表"}, {"any", "任意"}};
    const auto it = kLabels.find(type);
    return it == kLabels.end() ? type : it->second;
}

std::string value_type_name(const ExprValue& v) { return v.type_name(); }

bool check_op_types(const std::string& op, const std::string& left, const std::string& right,
                    std::string& error);
bool check_unary_types(const std::string& op, const std::string& operand, std::string& error);

// ---------- 词法 ----------

struct Token {
    enum class Kind { Num, Str, Bool, Name, Op, LParen, RParen, LBracket, RBracket, Comma, Eof };
    Kind kind = Kind::Eof;
    std::string text;
    ExprValue value;
    std::size_t pos = 0;  // 1 起的列号
};

bool is_word_char(char c) {
    const auto u = static_cast<unsigned char>(c);
    return std::isalnum(u) != 0 || c == '_' || c == '.';
}
bool is_name_start(char c) {
    const auto u = static_cast<unsigned char>(c);
    return std::isalpha(u) != 0 || c == '_';
}
bool is_name_char(char c) {
    const auto u = static_cast<unsigned char>(c);
    return std::isalnum(u) != 0 || c == '_';
}
std::string lower_ascii(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}
std::string upper_ascii(std::string s) {
    for (char& c : s) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    return s;
}

bool read_string(const std::string& s, std::size_t& i, Token& out, std::string& error) {
    const char quote = s[i];
    const std::size_t start = i++;
    std::string buf;
    while (i < s.size()) {
        const char c = s[i];
        if (c == '\\' && i + 1 < s.size()) {
            buf.push_back(s[i + 1]);
            i += 2;
            continue;
        }
        if (c == quote) {
            out.kind = Token::Kind::Str;
            out.text = s.substr(start, i + 1 - start);
            out.value = ExprValue::make_str(buf);
            out.pos = start + 1;
            ++i;
            return true;
        }
        buf.push_back(c);
        ++i;
    }
    error = "字符串缺少结束引号 '" + std::string(1, quote) + "'";
    return false;
}

// 单位白名单逐字对齐 Python infra/utils_parse.py 的 parse_speed / parse_fsize / parse_time。
const std::map<std::string, double>& unit_multipliers() {
    static const std::map<std::string, double> kUnits = {
        {"B/S", 1.0},
        {"KIB/S", 1024.0},
        {"MIB/S", 1024.0 * 1024.0},
        {"GIB/S", 1024.0 * 1024.0 * 1024.0},
        {"B", 1.0},
        {"KIB", 1024.0},
        {"MIB", 1024.0 * 1024.0},
        {"GIB", 1024.0 * 1024.0 * 1024.0},
        {"TIB", 1024.0 * 1024.0 * 1024.0 * 1024.0},
        {"PIB", 1024.0 * 1024.0 * 1024.0 * 1024.0 * 1024.0},
        {"S", 1.0},
        {"M", 60.0},
        {"H", 3600.0},
        {"D", 86400.0},
    };
    return kUnits;
}

bool ensure_boundary(const std::string& s, std::size_t i, const std::string& raw, std::size_t start,
                     std::string& error) {
    if (i < s.size() && is_word_char(s[i])) {
        error = "数字后紧跟非法字符: '" + sanitize_text_impl(raw + s[i]) +
                "'（想写单位请用合法单位, 如 KiB/H/D）";
        return false;
    }
    (void)start;
    return true;
}

bool read_number(const std::string& s, std::size_t& i, Token& out, std::string& error) {
    const std::size_t start = i;
    // hh:mm -> 当日分钟数 0-1439（先于裸数字匹配）。
    if (std::isdigit(static_cast<unsigned char>(s[i])) != 0) {
        std::size_t p = i;
        while (p < s.size() && std::isdigit(static_cast<unsigned char>(s[p])) != 0) ++p;
        const std::size_t digit_count = p - i;
        if (digit_count >= 1 && digit_count <= 2 && p < s.size() && s[p] == ':' &&
            p + 3 <= s.size() && std::isdigit(static_cast<unsigned char>(s[p + 1])) != 0 &&
            std::isdigit(static_cast<unsigned char>(s[p + 2])) != 0 &&
            (p + 3 == s.size() || (std::isdigit(static_cast<unsigned char>(s[p + 3])) == 0 &&
                                   s[p + 3] != ':'))) {
            // Python parse_hm 接受一位小时（如 1:00 = 60 分钟），仅两位小时乘 10。
            const int hour = digit_count == 2 ? (s[i] - '0') * 10 + (s[i + 1] - '0') : (s[i] - '0');
            const int minute = (s[p + 1] - '0') * 10 + (s[p + 2] - '0');
            if (hour > 23 || minute > 59) {
                error = "非法时间字面量 '" + sanitize_text_impl(s.substr(i, p + 3 - i)) + "': 小时或分钟越界";
                return false;
            }
            out.kind = Token::Kind::Num;
            out.text = s.substr(i, p + 3 - i);
            out.value = ExprValue::make_num(hour * 60 + minute);
            out.pos = start + 1;
            i = p + 3;
            return true;
        }
    }
    std::size_t p = i;
    while (p < s.size() && std::isdigit(static_cast<unsigned char>(s[p])) != 0) ++p;
    if (p < s.size() && s[p] == '.') {
        ++p;
        while (p < s.size() && std::isdigit(static_cast<unsigned char>(s[p])) != 0) ++p;
    }
    const std::string num_text = s.substr(i, p - i);
    double number = 0.0;
    try {
        number = std::stod(num_text);
    } catch (...) {
        error = "无法识别的数字 '" + s.substr(i, 1) + "'";
        return false;
    }

    // 单位按最长前缀匹配白名单（含 B/B/s，且拒绝 KB/MB/GB 等十进制写法）。
    std::size_t end = p;
    std::string raw = num_text;
    const auto& units = unit_multipliers();
    for (std::size_t len = std::min<std::size_t>(6, s.size() - p); len >= 1; --len) {
        const auto it = units.find(upper_ascii(s.substr(p, len)));
        if (it == units.end()) continue;
        if (!std::isfinite(number * it->second)) {
            error = "数值单位溢出: " + sanitize_text_impl(num_text + s.substr(p, len));
            return false;
        }
        number *= it->second;
        end = p + len;
        raw = num_text + s.substr(p, len);
        break;
    }
    if (!ensure_boundary(s, end, raw, start, error)) return false;
    out.kind = Token::Kind::Num;
    out.text = raw;
    out.value = ExprValue::make_num(number);
    out.pos = start + 1;
    i = end;
    return true;
}

bool tokenize(const std::string& s, std::vector<Token>& tokens, std::string& error) {
    if (rp::trim_copy(s).empty()) {
        error = "表达式不能为空";
        return false;
    }
    std::size_t i = 0;
    while (i < s.size()) {
        const char c = s[i];
        if (std::isspace(static_cast<unsigned char>(c)) != 0) {
            ++i;
            continue;
        }
        Token t;
        t.pos = i + 1;
        if (c == '\'' || c == '"') {
            if (!read_string(s, i, t, error)) return false;
            tokens.push_back(std::move(t));
            continue;
        }
        if (std::isdigit(static_cast<unsigned char>(c)) != 0) {
            if (!read_number(s, i, t, error)) return false;
            tokens.push_back(std::move(t));
            continue;
        }
        if (c == '(' || c == ')' || c == '[' || c == ']' || c == ',') {
            t.kind = c == '('   ? Token::Kind::LParen
                     : c == ')' ? Token::Kind::RParen
                     : c == '[' ? Token::Kind::LBracket
                     : c == ']' ? Token::Kind::RBracket
                                : Token::Kind::Comma;
            t.text = std::string(1, c);
            ++i;
            tokens.push_back(std::move(t));
            continue;
        }
        if (s.compare(i, 2, ">=") == 0 || s.compare(i, 2, "<=") == 0 ||
            s.compare(i, 2, "==") == 0 || s.compare(i, 2, "!=") == 0) {
            t.kind = Token::Kind::Op;
            t.text = s.substr(i, 2);
            i += 2;
            tokens.push_back(std::move(t));
            continue;
        }
        if (std::string("><=+-*/%~").find(c) != std::string::npos) {
            t.kind = Token::Kind::Op;
            t.text = std::string(1, c);
            ++i;
            tokens.push_back(std::move(t));
            continue;
        }
        if (is_name_start(c)) {
            std::size_t p = i;
            while (p < s.size() && is_name_char(s[p])) ++p;
            // 允许作用域点号，但点号后必须是名字首字符。
            while (p < s.size() && s[p] == '.' && p + 1 < s.size() && is_name_start(s[p + 1])) {
                p += 2;
                while (p < s.size() && is_name_char(s[p])) ++p;
            }
            const std::string word = s.substr(i, p - i);
            const std::string low = lower_ascii(word);
            i = p;
            if (low == "and" || low == "or" || low == "not" || low == "in") {
                if (word != low) {
                    error = "关键字必须小写: '" + word + "' -> '" + low + "'";
                    return false;
                }
                t.kind = Token::Kind::Op;
                t.text = low;
            } else if (low == "true" || low == "false") {
                if (word != low) {
                    error = "关键字必须小写: '" + word + "' -> '" + low + "'";
                    return false;
                }
                t.kind = Token::Kind::Bool;
                t.text = word;
                t.value = ExprValue::make_bool(low == "true");
            } else {
                t.kind = Token::Kind::Name;
                t.text = word;
            }
            tokens.push_back(std::move(t));
            continue;
        }
        error = "非法字符 '" + std::string(1, c) + "'";
        return false;
    }
    Token eof;
    eof.kind = Token::Kind::Eof;
    eof.pos = s.size() + 1;
    tokens.push_back(eof);
    return true;
}

// ---------- 语法（一层一个运算符） ----------

const std::set<std::string> kBinOps = {
    ">=", "<=", "==", "!=", "=", ">", "<", "and", "or", "in", "~", "+", "-", "*", "/", "%"};
const std::set<std::string> kUnaryOps = {"not", "-", "+"};

class Parser {
public:
    Parser(std::vector<Token> tokens, std::string text)
        : tokens_(std::move(tokens)), text_(std::move(text)) {}

    bool parse(NodePtr& out, std::string& error) {
        std::string used;
        if (!level_ex(out, used, error)) return false;
        if (peek().kind != Token::Kind::Eof) {
            if (peek().kind == Token::Kind::Op) {
                reject_second(used, peek().text, error);
                return false;
            }
            error = "表达式结尾有多余内容 '" + peek().text + "'";
            return false;
        }
        return check_literals(out, error);
    }

private:
    const Token& peek() const { return tokens_[index_]; }
    const Token& next() { return tokens_[index_++]; }

    bool reject_second(const std::string& used, const std::string& op, std::string& error) const {
        if (used.empty()) return true;
        error = "同一括号内只能有一个运算符(已有 '" + used + "', 又出现 '" + op +
                "') —— 请用括号分组, 如 (左) " + op + " (右)";
        return false;
    }

    bool level(NodePtr& out, std::string& error) {
        if (++depth_ > kMaxDepth) {
            error = "表达式嵌套超过上限 " + std::to_string(kMaxDepth) + " 层";
            return false;
        }
        std::string used;
        const bool ok = level_ex(out, used, error);
        --depth_;
        return ok;
    }

    bool level_ex(NodePtr& out, std::string& used, std::string& error) {
        NodePtr node;
        if (peek().kind == Token::Kind::Op && kUnaryOps.contains(peek().text)) {
            const Token op = next();
            if (!primary(node, error)) return false;
            if (op.text == "not") {
                used = op.text;
                node = make_node(Node::Type::Unary, op.text, {node});
            } else if (node->type == Node::Type::Lit && node->literal.kind == Type::Num) {
                // 一元 +/- 作用于数字字面量：折叠为字面量，不算运算符。
                const auto lit = ExprValue::make_num(
                    op.text == "-" ? -node->literal.num : node->literal.num);
                node = make_node(Node::Type::Lit, "", {});
                std::const_pointer_cast<Node>(node)->literal = lit;
            } else {
                used = op.text;
                node = make_node(Node::Type::Unary, op.text, {node});
            }
        } else {
            if (!primary(node, error)) return false;
        }
        if (peek().kind == Token::Kind::Op) {
            const Token op = peek();
            if (!kBinOps.contains(op.text)) {
                error = "运算符 '" + op.text + "' 不能出现在中缀位置";
                return false;
            }
            if (!reject_second(used, op.text, error)) return false;
            next();
            used = op.text;
            if (peek().kind == Token::Kind::Op) {
                reject_second(op.text, peek().text, error);
                return false;
            }
            NodePtr right;
            if (!primary(right, error)) return false;
            node = make_node(Node::Type::Binary, op.text == "=" ? "==" : op.text, {node, right});
        }
        out = std::move(node);
        return true;
    }

    bool primary(NodePtr& out, std::string& error) {
        const Token& t = peek();
        if (t.kind == Token::Kind::LParen) {
            next();
            NodePtr inner;
            if (!level(inner, error)) return false;
            if (peek().kind != Token::Kind::RParen) {
                error = "括号未闭合";
                return false;
            }
            next();
            out = inner;
            return true;
        }
        if (t.kind == Token::Kind::LBracket) return list_literal(out, error);
        if (t.kind == Token::Kind::Name) return name_or_call(out, error);
        if (t.kind == Token::Kind::Num || t.kind == Token::Kind::Str || t.kind == Token::Kind::Bool) {
            next();
            auto n = std::make_shared<Node>();
            n->type = Node::Type::Lit;
            n->literal = t.value;
            out = n;
            return true;
        }
        if (t.kind == Token::Kind::Op) {
            error = "缺少操作数: 运算符 '" + t.text + "' 位置不对";
            return false;
        }
        error = "意外的 '" + (t.kind == Token::Kind::Eof ? std::string("表达式结尾") : t.text) + "'";
        return false;
    }

    bool name_or_call(NodePtr& out, std::string& error) {
        const Token name = next();
        if (peek().kind != Token::Kind::LParen) {
            if (name.text.find('.') == std::string::npos) {
                error = "标识符必须带作用域前缀(tor.* / tracker.* / sys.*): '" + name.text + "'";
                return false;
            }
            out = make_node(Node::Type::Name, name.text, {});
            return true;
        }
        next();  // '('
        std::vector<NodePtr> args;
        if (peek().kind != Token::Kind::RParen) {
            while (true) {
                NodePtr arg;
                if (!level(arg, error)) return false;
                args.push_back(arg);
                if (peek().kind == Token::Kind::Comma) {
                    next();
                    continue;
                }
                break;
            }
        }
        if (peek().kind != Token::Kind::RParen) {
            error = "函数 '" + name.text + "' 的参数括号未闭合";
            return false;
        }
        next();
        if (name.text.find('.') != std::string::npos) {
            error = "函数名不带作用域前缀: '" + name.text + "'";
            return false;
        }
        out = make_node(Node::Type::Call, name.text, std::move(args));
        return true;
    }

    bool list_literal(NodePtr& out, std::string& error) {
        next();  // '['
        std::vector<NodePtr> items;
        if (peek().kind != Token::Kind::RBracket) {
            while (true) {
                NodePtr item;
                if (!level(item, error)) return false;
                items.push_back(item);
                if (peek().kind == Token::Kind::Comma) {
                    next();
                    continue;
                }
                break;
            }
        }
        if (peek().kind != Token::Kind::RBracket) {
            error = "列表字面量未闭合(缺少 ']')";
            return false;
        }
        next();
        out = make_node(Node::Type::ListLit, "", std::move(items));
        return true;
    }

    static NodePtr make_node(Node::Type type, std::string text, std::vector<NodePtr> children) {
        auto n = std::make_shared<Node>();
        n->type = type;
        n->text = std::move(text);
        n->children = std::move(children);
        return n;
    }

    static bool check_literals(const NodePtr& node, std::string& error) {
        if (!node) return true;
        if (node->type == Node::Type::Binary) {
            if (!check_literals(node->children[0], error) ||
                !check_literals(node->children[1], error)) return false;
            if (node->children[0]->type == Node::Type::Lit &&
                node->children[1]->type == Node::Type::Lit) {
                return check_op_types(node->text, value_type_name(node->children[0]->literal),
                                      value_type_name(node->children[1]->literal), error);
            }
            return true;
        }
        if (node->type == Node::Type::Unary) {
            if (!check_literals(node->children[0], error)) return false;
            if (node->children[0]->type == Node::Type::Lit) {
                return check_unary_types(node->text, value_type_name(node->children[0]->literal), error);
            }
            return true;
        }
        for (const auto& child : node->children) {
            if (!check_literals(child, error)) return false;
        }
        return true;
    }

    std::vector<Token> tokens_;
    std::string text_;
    std::size_t index_ = 0;
    int depth_ = 0;
};

// ---------- 静态类型表（对齐 Python rules/expr/env.py） ----------

const std::map<std::string, std::string>& name_table() {
    static const std::map<std::string, std::string> kTable = {
        // A. 种子快照字段
        {"tor.hash", "str"}, {"tor.name", "str"}, {"tor.save_path", "str"},
        {"tor.content_path", "str"}, {"tor.size", "num"}, {"tor.total_size", "num"},
        {"tor.tags_raw", "str"}, {"tor.category", "str"}, {"tor.state", "str"},
        {"tor.downloaded", "num"}, {"tor.uploaded", "num"}, {"tor.dlspeed", "num"},
        {"tor.upspeed", "num"}, {"tor.seeding_time", "num"}, {"tor.ratio", "num"},
        {"tor.amount_left", "num"}, {"tor.completed", "num"}, {"tor.progress", "num"},
        {"tor.dl_limit", "num"}, {"tor.up_limit", "num"}, {"tor.added_on", "num"},
        {"tor.seq_dl", "bool"}, {"tor.f_l_piece_prio", "bool"}, {"tor.ratio_limit", "num"},
        {"tor.seeding_time_limit", "num"}, {"tor.inactive_seeding_time_limit", "num"},
        {"tor.share_limit_action", "str"},
        {"tor.downloaded_session", "num"}, {"tor.uploaded_session", "num"},
        {"tor.eta", "num"}, {"tor.time_active", "num"}, {"tor.last_activity", "num"},
        {"tor.availability", "num"}, {"tor.num_seeds", "num"}, {"tor.num_leechs", "num"},
        {"tor.num_complete", "num"}, {"tor.num_incomplete", "num"}, {"tor.tracker", "str"},
        {"tor.trackers_count", "num"}, {"tor.connections_count", "num"},
        {"tor.connections_limit", "num"}, {"tor.reannounce_in", "num"}, {"tor.reannounce", "num"},
        {"tor.max_ratio", "num"}, {"tor.max_seeding_time", "num"},
        {"tor.max_inactive_seeding_time", "num"}, {"tor.magnet_uri", "str"},
        {"tor.infohash_v1", "str"}, {"tor.infohash_v2", "str"}, {"tor.private", "bool"},
        {"tor.comment", "str"}, {"tor.created_by", "str"}, {"tor.creation_date", "num"},
        {"tor.has_metadata", "bool"}, {"tor.piece_size", "num"}, {"tor.pieces_have", "num"},
        {"tor.pieces_num", "num"}, {"tor.auto_tmm", "bool"}, {"tor.download_path", "str"},
        {"tor.root_path", "str"}, {"tor.force_start", "bool"}, {"tor.super_seeding", "bool"},
        {"tor.priority", "num"}, {"tor.completion_on", "num"}, {"tor.seen_complete", "num"},
        {"tor.total_wasted", "num"}, {"tor.popularity", "num"},
        {"tor.has_tracker_error", "bool"}, {"tor.has_tracker_warning", "bool"},
        {"tor.has_other_announce_error", "bool"},
        {"tor.tags", "list"},
        // B. 派生值
        {"tor.is_downloading", "bool"}, {"tor.is_uploading", "bool"}, {"tor.is_complete", "bool"},
        {"tor.is_checking", "bool"}, {"tor.is_stopped", "bool"}, {"tor.is_paused", "bool"},
        {"tor.is_errored", "bool"},
        {"tor.progress_pct", "num"}, {"tor.tags_count", "num"},
        {"tor.hr_condition_met", "bool"}, {"tor.hr_local_triggered", "bool"},
        {"tor.hr_satisfied", "bool"}, {"tor.age", "num"}, {"tor.idle", "num"},
        // C. 站点配置
        {"tracker.name", "str"}, {"tracker.groups", "list"},
        {"tracker.names", "list"}, {"tracker.url", "str"},
        // D. 环境与全局
        {"sys.now", "num"}, {"sys.hour", "num"}, {"sys.minute", "num"},
        {"sys.time_of_day", "num"}, {"sys.dow", "num"}, {"sys.dom", "num"},
        {"sys.torrent_count", "num"}, {"sys.downloading_count", "num"},
        {"sys.seeding_count", "num"},
        {"sys.upload_today", "num"}, {"sys.download_today", "num"},
        {"sys.upload_month", "num"}, {"sys.download_month", "num"},
        {"sys.total_upload_today", "num"}, {"sys.total_download_today", "num"},
        {"sys.total_upload_month", "num"}, {"sys.total_download_month", "num"},
        {"sys.wan_upload_today", "num"}, {"sys.wan_download_today", "num"},
        {"sys.wan_upload_month", "num"}, {"sys.wan_download_month", "num"},
        {"sys.lan_upload_today", "num"}, {"sys.lan_download_today", "num"},
        {"sys.lan_upload_month", "num"}, {"sys.lan_download_month", "num"},
        {"sys.dl_speed", "num"}, {"sys.up_speed", "num"}, {"sys.dl_limit", "num"},
        {"sys.up_limit", "num"}, {"sys.alt_speed_on", "bool"},
    };
    return kTable;
}

struct FuncInfo {
    std::string result;
    std::vector<std::string> arg_types;
};

const std::map<std::string, FuncInfo>& func_table() {
    static const std::map<std::string, FuncInfo> kTable = {
        {"freespace", {"num", {"str"}}}, {"disk_total", {"num", {"str"}}},
        {"disk_used", {"num", {"str"}}}, {"exists", {"bool", {"str"}}},
        {"file_count", {"num", {}}},     {"raw", {"any", {"str"}}},
        {"len", {"num", {"any"}}},       {"abs", {"num", {"num"}}},
        {"round", {"num", {"num"}}},     {"min", {"num", {"num", "num"}}},
        {"max", {"num", {"num", "num"}}},
        {"days", {"num", {"num"}}},      {"hours", {"num", {"num"}}},
    };
    return kTable;
}

const std::set<std::string>& gated_name_set() {
    static const std::set<std::string> kGated = {
        "sys.upload_today", "sys.download_today", "sys.upload_month", "sys.download_month",
        "sys.total_upload_today", "sys.total_download_today", "sys.total_upload_month",
        "sys.total_download_month", "sys.wan_upload_today", "sys.wan_download_today",
        "sys.wan_upload_month", "sys.wan_download_month", "sys.lan_upload_today",
        "sys.lan_download_today", "sys.lan_upload_month", "sys.lan_download_month",
    };
    return kGated;
}

bool check_op_types(const std::string& op, const std::string& left, const std::string& right,
                    std::string& error) {
    if (left == "any" || right == "any") return true;
    const std::string arith = "+-*/%";
    if (op.size() == 1 && arith.find(op) != std::string::npos) {
        if (left != "num" || right != "num") {
            error = "'" + op + "' 两侧都必须是数值, 得到 " + type_label(left) + " 与 " + type_label(right);
            return false;
        }
        return true;
    }
    if (op == ">" || op == "<" || op == ">=" || op == "<=") {
        const bool same_num = left == "num" && right == "num";
        const bool same_str = left == "str" && right == "str";
        if (!same_num && !same_str) {
            error = "'" + op + "' 两侧必须同为数值或同为字符串, 得到 " + type_label(left) +
                    " 与 " + type_label(right);
            return false;
        }
        return true;
    }
    if (op == "==" || op == "!=") {
        if (left != right && !(left == "num" && right == "num")) {
            error = "'" + op + "' 两侧类型不一致: " + type_label(left) + " 与 " + type_label(right);
            return false;
        }
        return true;
    }
    if (op == "and" || op == "or") {
        if (left != "bool" || right != "bool") {
            error = "'" + op + "' 两侧都必须是布尔, 得到 " + type_label(left) + " 与 " + type_label(right);
            return false;
        }
        return true;
    }
    if (op == "in") {
        if (right != "list" && right != "str") {
            error = "'in' 右侧必须是列表或字符串, 得到 " + type_label(right);
            return false;
        }
        return true;
    }
    if (op == "~") {
        if (left != "str" || right != "str") {
            error = "'~' 两侧都必须是字符串(左侧为被匹配值, 右侧为模式), 得到 " +
                    type_label(left) + " 与 " + type_label(right);
            return false;
        }
        return true;
    }
    error = "未知运算符 '" + op + "'";
    return false;
}

bool check_unary_types(const std::string& op, const std::string& operand, std::string& error) {
    if (operand == "any") return true;
    if (op == "not") {
        if (operand != "bool") {
            error = "'not' 的操作数必须是布尔, 得到 " + type_label(operand);
            return false;
        }
        return true;
    }
    if (op == "-" || op == "+") {
        if (operand != "num") {
            error = "'" + op + "' 的操作数必须是数值, 得到 " + type_label(operand);
            return false;
        }
        return true;
    }
    error = "未知一元运算符 '" + op + "'";
    return false;
}

std::string result_type(const std::string& op) {
    return (op.size() == 1 && std::string("+-*/%").find(op) != std::string::npos) ? "num" : "bool";
}

std::string static_type(const NodePtr& node, std::string& error) {
    if (!node) return "any";
    switch (node->type) {
        case Node::Type::Lit: return value_type_name(node->literal);
        case Node::Type::Name: {
            const auto it = name_table().find(node->text);
            if (it == name_table().end()) {
                error = "未知取值 '" + node->text + "'";
                return "any";
            }
            return it->second;
        }
        case Node::Type::Call: {
            const auto it = func_table().find(node->text);
            if (it == func_table().end()) {
                error = "未知函数 '" + node->text + "'";
                return "any";
            }
            if (node->children.size() != it->second.arg_types.size()) {
                std::string want;
                for (std::size_t i = 0; i < it->second.arg_types.size(); ++i) {
                    if (i) want += "/";
                    want += std::to_string(i + 1);
                }
                error = "函数 '" + node->text + "' 参数个数应为 " + want +
                        ", 得到 " + std::to_string(node->children.size());
                return "any";
            }
            for (std::size_t i = 0; i < node->children.size(); ++i) {
                const std::string got = static_type(node->children[i], error);
                if (!error.empty()) return "any";
                const std::string& want = it->second.arg_types[i];
                if (want != "any" && got != "any" && got != want) {
                    error = "函数 '" + node->text + "' 的参数类型应为 " + type_label(want) +
                            ", 得到 " + type_label(got);
                    return "any";
                }
            }
            return it->second.result;
        }
        case Node::Type::ListLit: {
            for (const auto& item : node->children) {
                static_type(item, error);
                if (!error.empty()) return "any";
            }
            return "list";
        }
        case Node::Type::Unary: {
            const std::string operand = static_type(node->children[0], error);
            if (!error.empty()) return "any";
            if (!check_unary_types(node->text, operand, error)) return "any";
            return result_type(node->text);
        }
        case Node::Type::Binary: {
            const std::string left = static_type(node->children[0], error);
            if (!error.empty()) return "any";
            const std::string right = static_type(node->children[1], error);
            if (!error.empty()) return "any";
            if (!check_op_types(node->text, left, right, error)) return "any";
            return result_type(node->text);
        }
    }
    return "any";
}

void collect_names(const NodePtr& node, std::set<std::string>& out) {
    if (!node) return;
    if (node->type == Node::Type::Name) out.insert(node->text);
    for (const auto& child : node->children) collect_names(child, out);
}

// ---------- 求值 ----------

bool as_num(const ExprValue& v, const std::string& op, ExprValue& out, std::string& error) {
    if (v.kind != Type::Num) {
        error = "'" + op + "' 的操作数必须是数值, 得到 " + type_label(v.type_name());
        return false;
    }
    out = v;
    return true;
}

bool as_bool(const ExprValue& v, const std::string& op, std::string& error) {
    if (v.kind != Type::Bool) {
        error = "'" + op + "' 的操作数必须是布尔, 得到 " + type_label(v.type_name());
        return false;
    }
    return true;
}

std::string value_key(const ExprValue& v) {
    switch (v.kind) {
        case Type::Num: {
            // %.17g 保证不同 double 得到不同 key; -0.0 折算为 0.0(对齐 Python hash(0)==hash(-0.0))。
            const double normalized = v.num == 0.0 ? 0.0 : v.num;
            char buf[32];
            std::snprintf(buf, sizeof(buf), "%.17g", normalized);
            return std::string("n:") + buf;
        }
        case Type::Bool: {
            // Python bool 是 int 子类, 集合成员测试 True==1 同哈希 —— bool 折算为 num 键。
            char buf[32];
            std::snprintf(buf, sizeof(buf), "%.17g", v.boolean ? 1.0 : 0.0);
            return std::string("n:") + buf;
        }
        case Type::Str: return "s:" + v.str;
        case Type::List: {
            std::string out = "l:[";
            for (const auto& item : v.list) out += value_key(item) + ",";
            return out + "]";
        }
    }
    return "?";
}

bool values_equal(const ExprValue& lhs, const ExprValue& rhs, bool& equal, std::string& error) {
    if (lhs.kind != rhs.kind) {
        error = "'==' 两侧类型不一致: " + type_label(lhs.type_name()) + " 与 " +
                type_label(rhs.type_name());
        return false;
    }
    if (lhs.kind == Type::List) {
        // Python 容器形态归一化：两侧统一按集合比较（无序去重），元素可为数值/布尔/字符串。
        std::set<std::string> a, b;
        for (const auto& item : lhs.list) a.insert(value_key(item));
        for (const auto& item : rhs.list) b.insert(value_key(item));
        equal = a == b;
        return true;
    }
    equal = value_key(lhs) == value_key(rhs);
    return true;
}

// 编译期校验 '~' 字面量模式，避免非法正则在求值期静默返回 false 或触发 ReDoS。
bool validate_patterns(const NodePtr& node, std::string& error) {
    if (!node) return true;
    if (node->type == Node::Type::Binary && node->text == "~" && node->children.size() == 2 &&
        node->children[1]->type == Node::Type::Lit && node->children[1]->literal.kind == Type::Str) {
        if (!rp::validate_regex_pattern(node->children[1]->literal.str, &error)) return false;
    }
    for (const auto& child : node->children) {
        if (!validate_patterns(child, error)) return false;
    }
    return true;
}

bool match_value_pattern(const std::string& value, const std::string& raw_pattern) {
    std::string core;
    bool ignore_case = false;
    bool is_regex = false;
    rp::split_pattern(raw_pattern, core, ignore_case, is_regex);
    if (!is_regex) {
        return ignore_case ? lower_ascii(value) == lower_ascii(core) : value == core;
    }
    return rp::regex_search_cached(core, ignore_case, value);
}

bool eval_node(const NodePtr& node, const NameResolver& resolve_name, const CallResolver& resolve_call,
               ExprValue& out, std::string& error) {
    switch (node->type) {
        case Node::Type::Lit:
            out = node->literal;
            return true;
        case Node::Type::Name:
            return resolve_name(node->text, out, error);
        case Node::Type::Call: {
            std::vector<ExprValue> args;
            args.reserve(node->children.size());
            for (const auto& child : node->children) {
                ExprValue value;
                if (!eval_node(child, resolve_name, resolve_call, value, error)) return false;
                args.push_back(std::move(value));
            }
            return resolve_call(node->text, args, out, error);
        }
        case Node::Type::ListLit: {
            std::vector<ExprValue> items;
            for (const auto& child : node->children) {
                ExprValue value;
                if (!eval_node(child, resolve_name, resolve_call, value, error)) return false;
                if (value.kind == Type::List) {
                    error = "列表字面量元素不能是列表";
                    return false;
                }
                items.push_back(std::move(value));
            }
            out = ExprValue::make_list(std::move(items));
            return true;
        }
        case Node::Type::Unary: {
            ExprValue operand;
            if (!eval_node(node->children[0], resolve_name, resolve_call, operand, error)) return false;
            if (node->text == "not") {
                if (!as_bool(operand, "not", error)) return false;
                out = ExprValue::make_bool(!operand.boolean);
                return true;
            }
            ExprValue num;
            if (!as_num(operand, node->text, num, error)) return false;
            out = ExprValue::make_num(node->text == "-" ? -num.num : num.num);
            return true;
        }
        case Node::Type::Binary: {
            const std::string& op = node->text;
            // 短路：and / or 右侧不必求值。
            if (op == "and" || op == "or") {
                ExprValue left;
                if (!eval_node(node->children[0], resolve_name, resolve_call, left, error)) return false;
                if (!as_bool(left, op, error)) return false;
                if (op == "and" && !left.boolean) {
                    out = ExprValue::make_bool(false);
                    return true;
                }
                if (op == "or" && left.boolean) {
                    out = ExprValue::make_bool(true);
                    return true;
                }
                ExprValue right;
                if (!eval_node(node->children[1], resolve_name, resolve_call, right, error)) return false;
                if (!as_bool(right, op, error)) return false;
                out = ExprValue::make_bool(right.boolean);
                return true;
            }
            ExprValue left;
            ExprValue right;
            if (!eval_node(node->children[0], resolve_name, resolve_call, left, error)) return false;
            if (!eval_node(node->children[1], resolve_name, resolve_call, right, error)) return false;
            if (op.size() == 1 && std::string("+-*/%").find(op) != std::string::npos) {
                ExprValue l;
                ExprValue r;
                if (!as_num(left, op, l, error) || !as_num(right, op, r, error)) return false;
                if ((op == "/" || op == "%") && r.num == 0.0) {
                    error = "'" + op + "' 的除数为 0";
                    return false;
                }
                double result = 0.0;
                if (op == "+") result = l.num + r.num;
                else if (op == "-") result = l.num - r.num;
                else if (op == "*") result = l.num * r.num;
                else if (op == "/") result = l.num / r.num;
                else {
                    result = std::fmod(l.num, r.num);
                    // Python 的 % 与除数同号；C fmod 与被除数同号。
                    if (result != 0.0 && ((result < 0.0) != (r.num < 0.0))) result += r.num;
                }
                out = ExprValue::make_num(result);
                return true;
            }
            if (op == ">" || op == "<" || op == ">=" || op == "<=") {
                bool num_pair = left.kind == Type::Num && right.kind == Type::Num;
                bool str_pair = left.kind == Type::Str && right.kind == Type::Str;
                if (!num_pair && !str_pair) {
                    error = "'" + op + "' 两侧必须同为数值或同为字符串, 得到 " +
                            type_label(left.type_name()) + " 与 " + type_label(right.type_name());
                    return false;
                }
                bool result = false;
                if (num_pair) {
                    result = op == ">"   ? left.num > right.num
                           : op == "<"   ? left.num < right.num
                           : op == ">="  ? left.num >= right.num
                                         : left.num <= right.num;
                } else {
                    result = op == ">"   ? left.str > right.str
                           : op == "<"   ? left.str < right.str
                           : op == ">="  ? left.str >= right.str
                                         : left.str <= right.str;
                }
                out = ExprValue::make_bool(result);
                return true;
            }
            if (op == "==" || op == "!=") {
                bool equal = false;
                if (!values_equal(left, right, equal, error)) return false;
                out = ExprValue::make_bool(op == "==" ? equal : !equal);
                return true;
            }
            if (op == "in") {
                if (right.kind == Type::List) {
                    const std::string needle = value_key(left);
                    bool hit = false;
                    for (const auto& item : right.list) {
                        if (value_key(item) == needle) {
                            hit = true;
                            break;
                        }
                    }
                    out = ExprValue::make_bool(hit);
                    return true;
                }
                if (right.kind == Type::Str) {
                    if (left.kind != Type::Str) {
                        error = "'in' 的左侧必须是字符串(右侧为字符串时)";
                        return false;
                    }
                    out = ExprValue::make_bool(right.str.find(left.str) != std::string::npos);
                    return true;
                }
                error = "'in' 右侧不是可容纳取值的容器: " + type_label(right.type_name());
                return false;
            }
            if (op == "~") {
                if (right.kind != Type::Str) {
                    error = "'~' 右侧必须是字符串(模式)";
                    return false;
                }
                if (left.kind == Type::List) {
                    bool hit = false;
                    for (const auto& item : left.list) {
                        if (item.kind == Type::Str && match_value_pattern(item.str, right.str)) {
                            hit = true;
                            break;
                        }
                    }
                    out = ExprValue::make_bool(hit);
                    return true;
                }
                if (left.kind != Type::Str) {
                    error = "'~' 左侧必须是字符串或字符串列表";
                    return false;
                }
                out = ExprValue::make_bool(match_value_pattern(left.str, right.str));
                return true;
            }
            error = "未知运算符 '" + op + "'";
            return false;
        }
    }
    error = "无法求值的节点";
    return false;
}

}  // namespace

std::string sanitize_text(const std::string& raw) { return sanitize_text_impl(raw); }

std::optional<std::string> name_static_type(const std::string& name) {
    const auto it = name_table().find(name);
    if (it == name_table().end()) return std::nullopt;
    return it->second;
}

std::optional<std::string> func_return_type(const std::string& name) {
    const auto it = func_table().find(name);
    if (it == func_table().end()) return std::nullopt;
    return it->second.result;
}

std::optional<ExprProgram> compile_expr(const std::string& text, std::string& error) {
    error.clear();  // 成功路径不留残留：调用方可能复用错误串
    if (text.size() > kMaxExprLength) {
        error = "表达式过长(上限 " + std::to_string(kMaxExprLength) + " 字符)";
        return std::nullopt;
    }
    auto fail = [&]() -> std::optional<ExprProgram> {
        error = sanitize_text_impl(error);
        return std::nullopt;
    };
    std::vector<Token> tokens;
    if (!tokenize(text, tokens, error)) return fail();
    Parser parser(std::move(tokens), text);
    NodePtr root;
    if (!parser.parse(root, error)) return fail();
    const std::string result = static_type(root, error);
    if (!error.empty()) return fail();
    if (!validate_patterns(root, error)) return fail();
    if (result != "bool") {
        error = "条件表达式的结果必须是布尔, 得到 " + type_label(result);
        return fail();
    }
    return ExprProgram{text, std::move(root)};
}

std::vector<std::string> gated_names(const ExprProgram& program) {
    std::set<std::string> found;
    collect_names(program.root, found);
    std::vector<std::string> out;
    for (const auto& name : found) {
        if (gated_name_set().contains(name)) out.push_back(name);
    }
    return out;
}

bool evaluate_expr(const ExprProgram& program, const NameResolver& resolve_name,
                   const CallResolver& resolve_call, ExprValue& out, std::string& error) {
    error.clear();  // 成功路径不留残留：调用方可能复用错误串
    const bool ok = eval_node(program.root, resolve_name, resolve_call, out, error);
    if (!ok) error = sanitize_text_impl(error);
    return ok;
}

}  // namespace auto_qb::contracts::expr
