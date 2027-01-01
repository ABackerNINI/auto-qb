#pragma once

#include <cstddef>
#include <map>
#include <stdexcept>
#include <string>
#include <variant>
#include <vector>

namespace auto_qb::hr {

constexpr int kMaxBencodeDepth = 64;

class BencodeError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

struct BValue {
    using List = std::vector<BValue>;
    using Dict = std::map<std::string, BValue>;
    using Variant = std::variant<std::string, long long, List, Dict>;
    Variant value;

    BValue() : value(std::string{}) {}
    explicit BValue(std::string v) : value(std::move(v)) {}
    explicit BValue(long long v) : value(v) {}
    explicit BValue(List v) : value(std::move(v)) {}
    explicit BValue(Dict v) : value(std::move(v)) {}

    bool is_bytes() const { return std::holds_alternative<std::string>(value); }
    bool is_int() const { return std::holds_alternative<long long>(value); }
    bool is_list() const { return std::holds_alternative<List>(value); }
    bool is_dict() const { return std::holds_alternative<Dict>(value); }
    const std::string& as_bytes() const { return std::get<std::string>(value); }
    long long as_int() const { return std::get<long long>(value); }
    const List& as_list() const { return std::get<List>(value); }
    const Dict& as_dict() const { return std::get<Dict>(value); }
    std::string& as_bytes() { return std::get<std::string>(value); }
    List& as_list() { return std::get<List>(value); }
    Dict& as_dict() { return std::get<Dict>(value); }
};

std::pair<BValue, std::size_t> bdecode(const std::string& data, std::size_t pos = 0, int depth = 0);
std::size_t bdecode_skip(const std::string& data, std::size_t pos, int depth = 0);

// 最小 bencode 编码器: 只收 bdecode 闭包内类型(bytes/int/list/dict), 字典按键字节序排序。
// 编码产物再 bdecode 必须与原值逐键一致(往返自校验不变量); 解码域外类型抛 BencodeError。
std::string bencode(const BValue& value);

// 返回顶层 info 值的原始字节跨度 [start, end)；不是字典/缺 info/畸形均抛出。
std::pair<std::size_t, std::size_t> info_span(const std::string& data);

struct InfohashResult {
    std::string v1;
    std::string v2;
    BValue info;
};

InfohashResult compute_infohashes(const std::string& data);
std::string torrent_display_name(const BValue& info);

std::string sha1_hex(const std::string& data);
std::string sha256_hex(const std::string& data);

}  // namespace auto_qb::hr