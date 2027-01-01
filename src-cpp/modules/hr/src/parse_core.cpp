#include "auto_qb/hr/bencode.hpp"
#include "auto_qb/hr/parse.hpp"

#include <algorithm>
#include <cctype>
#include <climits>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <functional>
#include <iomanip>
#include <regex>
#include <sstream>

namespace auto_qb::hr {
namespace {

bool is_digit(char c) { return c >= '0' && c <= '9'; }

// ---------------- SHA1 / SHA256 (portable, no OpenSSL dependency) ----------------
inline std::uint32_t rol(unsigned int v, int n) { return (v << n) | (v >> (32 - n)); }
inline std::uint32_t ror(unsigned int v, int n) { return (v >> n) | (v << (32 - n)); }

std::string hex_bytes(const unsigned char* data, std::size_t len) {
    static const char* hex = "0123456789abcdef";
    std::string out;
    out.reserve(len * 2);
    for (std::size_t i = 0; i < len; ++i) {
        out.push_back(hex[data[i] >> 4]);
        out.push_back(hex[data[i] & 0x0f]);
    }
    return out;
}

std::string sha1_raw(const std::string& msg) {
    std::string m = msg;
    std::uint64_t bitlen = static_cast<std::uint64_t>(m.size()) * 8;
    m.push_back(static_cast<char>(0x80));
    while ((m.size() % 64) != 56) m.push_back(0);
    for (int i = 7; i >= 0; --i) m.push_back(static_cast<char>((bitlen >> (i * 8)) & 0xff));
    std::uint32_t h0 = 0x67452301, h1 = 0xEFCDAB89, h2 = 0x98BADCFE, h3 = 0x10325476, h4 = 0xC3D2E1F0;
    for (std::size_t chunk = 0; chunk < m.size(); chunk += 64) {
        std::uint32_t w[80];
        for (int i = 0; i < 16; ++i) {
            const unsigned char* p = reinterpret_cast<const unsigned char*>(&m[chunk + i * 4]);
            w[i] = (static_cast<std::uint32_t>(p[0]) << 24) | (static_cast<std::uint32_t>(p[1]) << 16) |
                   (static_cast<std::uint32_t>(p[2]) << 8) | static_cast<std::uint32_t>(p[3]);
        }
        for (int i = 16; i < 80; ++i) w[i] = rol(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
        std::uint32_t a = h0, b = h1, c = h2, d = h3, e = h4;
        for (int i = 0; i < 80; ++i) {
            std::uint32_t f, k;
            if (i < 20) { f = (b & c) | ((~b) & d); k = 0x5A827999; }
            else if (i < 40) { f = b ^ c ^ d; k = 0x6ED9EBA1; }
            else if (i < 60) { f = (b & c) | (b & d) | (c & d); k = 0x8F1BBCDC; }
            else { f = b ^ c ^ d; k = 0xCA62C1D6; }
            std::uint32_t temp = rol(a, 5) + f + e + k + w[i];
            e = d; d = c; c = rol(b, 30); b = a; a = temp;
        }
        h0 += a; h1 += b; h2 += c; h3 += d; h4 += e;
    }
    std::string out;
    for (std::uint32_t h : {h0, h1, h2, h3, h4}) {
        for (int i = 3; i >= 0; --i) out.push_back(static_cast<char>((h >> (i * 8)) & 0xff));
    }
    return out;
}

std::string sha256_raw(const std::string& msg) {
    static const std::uint32_t k[64] = {
        0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
        0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
        0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
        0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
        0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
        0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
        0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
        0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
    std::string m = msg;
    std::uint64_t bitlen = static_cast<std::uint64_t>(m.size()) * 8;
    m.push_back(static_cast<char>(0x80));
    while ((m.size() % 64) != 56) m.push_back(0);
    for (int i = 7; i >= 0; --i) m.push_back(static_cast<char>((bitlen >> (i * 8)) & 0xff));
    std::uint32_t h[8] = {0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
    for (std::size_t chunk = 0; chunk < m.size(); chunk += 64) {
        std::uint32_t w[64];
        for (int i = 0; i < 16; ++i) {
            const unsigned char* p = reinterpret_cast<const unsigned char*>(&m[chunk + i * 4]);
            w[i] = (static_cast<std::uint32_t>(p[0]) << 24) | (static_cast<std::uint32_t>(p[1]) << 16) |
                   (static_cast<std::uint32_t>(p[2]) << 8) | static_cast<std::uint32_t>(p[3]);
        }
        for (int i = 16; i < 64; ++i) {
            std::uint32_t s0 = ror(w[i - 15], 7) ^ ror(w[i - 15], 18) ^ (w[i - 15] >> 3);
            std::uint32_t s1 = ror(w[i - 2], 17) ^ ror(w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        std::uint32_t a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
        for (int i = 0; i < 64; ++i) {
            std::uint32_t S1 = ror(e, 6) ^ ror(e, 11) ^ ror(e, 25);
            std::uint32_t ch = (e & f) ^ ((~e) & g);
            std::uint32_t temp1 = hh + S1 + ch + k[i] + w[i];
            std::uint32_t S0 = ror(a, 2) ^ ror(a, 13) ^ ror(a, 22);
            std::uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            std::uint32_t temp2 = S0 + maj;
            hh = g; g = f; f = e; e = d + temp1; d = c; c = b; b = a; a = temp1 + temp2;
        }
        h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    std::string out;
    for (int j = 0; j < 8; ++j) {
        for (int i = 3; i >= 0; --i) out.push_back(static_cast<char>((h[j] >> (i * 8)) & 0xff));
    }
    return out;
}

std::string read_bytes(const std::string& data, std::size_t& pos) {
    if (pos >= data.size()) throw BencodeError("意外结束");
    std::size_t start = pos;
    while (pos < data.size() && is_digit(data[pos])) ++pos;
    if (pos >= data.size() || data[pos] != ':') throw BencodeError("字节串缺少分隔符");
    std::size_t len_pos = start;
    if (len_pos == pos) throw BencodeError("非法字节串");
    if (data[len_pos] == '0' && len_pos + 1 < pos) throw BencodeError("字节串长度前导零");
    std::size_t len = 0;
    for (std::size_t i = len_pos; i < pos; ++i) {
        std::size_t d = static_cast<std::size_t>(data[i] - '0');
        if (len > (static_cast<std::size_t>(-1) - d) / 10) throw BencodeError("字节串长度越界");
        len = len * 10 + d;
    }
    ++pos;  // ':'
    if (len > data.size() - pos) throw BencodeError("字节串长度越界");
    std::string out = data.substr(pos, len);
    pos += len;
    return out;
}

long long read_int(const std::string& data, std::size_t& pos) {
    if (pos >= data.size() || data[pos] != 'i') throw BencodeError("非法整数");
    ++pos;
    std::size_t end = data.find('e', pos);
    if (end == std::string::npos) throw BencodeError("整数未闭合");
    std::string body = data.substr(pos, end - pos);
    if (body.empty()) throw BencodeError("空整数");
    bool neg = body[0] == '-';
    std::size_t idx = neg ? 1 : 0;
    if (idx >= body.size()) throw BencodeError("非法整数");
    for (std::size_t i = idx; i < body.size(); ++i) {
        if (!is_digit(body[i])) throw BencodeError("非法整数字符");
    }
    if (body.size() - idx > 1 && body[idx] == '0') throw BencodeError("非规范整数: 前导零");
    if (neg && body.substr(1) == "0") throw BencodeError("非规范整数: -0");
    unsigned long long mag = 0;
    for (std::size_t i = idx; i < body.size(); ++i) {
        unsigned d = static_cast<unsigned>(body[i] - '0');
        if (mag > (static_cast<unsigned long long>(LLONG_MAX) + (neg ? 1ULL : 0ULL) - d) / 10) {
            throw BencodeError("整数溢出");
        }
        mag = mag * 10 + d;
    }
    pos = end + 1;
    if (neg) {
        if (mag == static_cast<unsigned long long>(LLONG_MAX) + 1ULL) return LLONG_MIN;
        return -static_cast<long long>(mag);
    }
    return static_cast<long long>(mag);
}

BValue decode_value(const std::string& data, std::size_t& pos, int depth) {
    if (depth > kMaxBencodeDepth) throw BencodeError("bencode 嵌套过深");
    if (pos >= data.size()) throw BencodeError("数据意外结束");
    char c = data[pos];
    if (c == 'i') return BValue(read_int(data, pos));
    if (c >= '0' && c <= '9') return BValue(read_bytes(data, pos));
    if (c == 'l') {
        ++pos;
        BValue::List list;
        while (pos < data.size() && data[pos] != 'e') list.push_back(decode_value(data, pos, depth + 1));
        if (pos >= data.size()) throw BencodeError("列表未闭合");
        ++pos;
        return BValue(std::move(list));
    }
    if (c == 'd') {
        ++pos;
        BValue::Dict dict;
        while (pos < data.size() && data[pos] != 'e') {
            if (!is_digit(data[pos])) throw BencodeError("字典键必须是字节串");
            std::string key = read_bytes(data, pos);
            BValue val = decode_value(data, pos, depth + 1);
            dict[key] = std::move(val);
        }
        if (pos >= data.size()) throw BencodeError("字典未闭合");
        ++pos;
        return BValue(std::move(dict));
    }
    throw BencodeError("非法 bencode 首字节");
}

void skip_value(const std::string& data, std::size_t& pos, int depth) {
    if (depth > kMaxBencodeDepth) throw BencodeError("bencode 嵌套过深");
    if (pos >= data.size()) throw BencodeError("数据意外结束");
    char c = data[pos];
    if (c == 'i') { (void)read_int(data, pos); return; }
    if (c >= '0' && c <= '9') { (void)read_bytes(data, pos); return; }
    if (c == 'l') {
        ++pos;
        while (pos < data.size() && data[pos] != 'e') skip_value(data, pos, depth + 1);
        if (pos >= data.size()) throw BencodeError("列表未闭合");
        ++pos;
        return;
    }
    if (c == 'd') {
        ++pos;
        while (pos < data.size() && data[pos] != 'e') {
            if (!is_digit(data[pos])) throw BencodeError("字典键必须是字节串");
            std::string key = read_bytes(data, pos);
            (void)key;
            skip_value(data, pos, depth + 1);
        }
        if (pos >= data.size()) throw BencodeError("字典未闭合");
        ++pos;
        return;
    }
    throw BencodeError("非法 bencode 首字节");
}

std::string utf8_replace(const std::string& bytes) {
    std::string out;
    std::size_t i = 0;
    auto cont = [&](std::size_t p) { return p < bytes.size() && (static_cast<unsigned char>(bytes[p]) & 0xC0) == 0x80; };
    while (i < bytes.size()) {
        unsigned char c = static_cast<unsigned char>(bytes[i]);
        std::size_t need = 0;
        if (c < 0x80) { out.push_back(static_cast<char>(c)); ++i; continue; }
        else if ((c & 0xE0) == 0xC0) { need = 1; if (c < 0xC2) need = 99; }
        else if ((c & 0xF0) == 0xE0) need = 2;
        else if ((c & 0xF8) == 0xF0) { need = 3; if (c > 0xF4) need = 99; }
        else need = 99;
        if (need != 99 && i + need < bytes.size()) {
            bool ok = true;
            for (std::size_t j = 1; j <= need; ++j) if (!cont(i + j)) { ok = false; break; }
            if (ok) {
                out.append(bytes, i, need + 1);
                i += need + 1;
                continue;
            }
        }
        out += "\xEF\xBF\xBD";
        ++i;
    }
    return out;
}

std::string decode_entities(const std::string& raw) {
    std::string out;
    for (std::size_t i = 0; i < raw.size();) {
        if (raw[i] != '&') { out.push_back(raw[i++]); continue; }
        std::size_t semi = raw.find(';', i + 1);
        if (semi == std::string::npos || semi - i > 12) { out.push_back(raw[i++]); continue; }
        std::string ent = raw.substr(i + 1, semi - i - 1);
        bool handled = true;
        unsigned long cp = 0;
        if (!ent.empty() && ent[0] == '#') {
            try {
                if (ent.size() > 1 && (ent[1] == 'x' || ent[1] == 'X')) cp = std::stoul(ent.substr(2), nullptr, 16);
                else cp = std::stoul(ent.substr(1), nullptr, 10);
            } catch (...) { handled = false; }
        } else if (ent == "amp") cp = '&';
        else if (ent == "lt") cp = '<';
        else if (ent == "gt") cp = '>';
        else if (ent == "quot") cp = '"';
        else if (ent == "apos") cp = '\'';
        else if (ent == "nbsp") cp = 0xA0;
        else handled = false;
        if (!handled) { out.push_back(raw[i++]); continue; }
        if (cp < 0x80) out.push_back(static_cast<char>(cp));
        else if (cp < 0x800) {
            out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        } else if (cp < 0x10000) {
            out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        } else {
            out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        }
        i = semi + 1;
    }
    return out;
}

std::string html_unescape_simple(const std::string& s) { return decode_entities(s); }

std::vector<Row> parse_html_rows(const std::string& html) {
    std::vector<Row> root;
    std::vector<Row*> row_stack;
    std::vector<Cell*> cell_stack;
    std::size_t i = 0;
    auto lower = [](std::string s) {
        std::transform(s.begin(), s.end(), s.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        return s;
    };
    while (i < html.size()) {
        if (html[i] == '<') {
            if (i + 3 < html.size() && html.compare(i, 4, "<!--") == 0) {
                std::size_t end = html.find("-->", i + 4);
                i = end == std::string::npos ? html.size() : end + 3;
                continue;
            }
            std::size_t end = html.find('>', i + 1);
            if (end == std::string::npos) break;
            std::string inside = html.substr(i + 1, end - i - 1);
            i = end + 1;
            bool closing = !inside.empty() && inside[0] == '/';
            std::size_t p = closing ? 1 : 0;
            std::size_t name_start = p;
            while (p < inside.size() && !std::isspace(static_cast<unsigned char>(inside[p])) && inside[p] != '/') ++p;
            std::string tag = lower(inside.substr(name_start, p - name_start));
            if (closing) {
                if ((tag == "td" || tag == "th") && !cell_stack.empty()) cell_stack.pop_back();
                else if (tag == "tr" && !row_stack.empty()) row_stack.pop_back();
                continue;
            }
            if (tag == "tr") {
                if (!cell_stack.empty()) {
                    cell_stack.back()->rows.emplace_back();
                    row_stack.push_back(&cell_stack.back()->rows.back());
                } else {
                    root.emplace_back();
                    row_stack.push_back(&root.back());
                }
            } else if ((tag == "td" || tag == "th") && !row_stack.empty()) {
                row_stack.back()->cells.emplace_back();
                cell_stack.push_back(&row_stack.back()->cells.back());
            } else if (tag == "a" && !cell_stack.empty()) {
                std::string attrs = inside.substr(p);
                std::string la = lower(attrs);
                std::size_t hp = la.find("href");
                if (hp != std::string::npos) {
                    std::size_t eq = attrs.find('=', hp + 4);
                    if (eq != std::string::npos) {
                        std::size_t q = eq + 1;
                        while (q < attrs.size() && std::isspace(static_cast<unsigned char>(attrs[q]))) ++q;
                        if (q < attrs.size() && (attrs[q] == '"' || attrs[q] == '\'')) {
                            char quote = attrs[q];
                            std::size_t qe = attrs.find(quote, q + 1);
                            if (qe != std::string::npos) {
                                std::string href = html_unescape_simple(attrs.substr(q + 1, qe - q - 1));
                                if (!href.empty()) cell_stack.back()->hrefs.push_back(href);
                            }
                        } else {
                            std::size_t qe = q;
                            while (qe < attrs.size() && !std::isspace(static_cast<unsigned char>(attrs[qe]))) ++qe;
                            std::string href = html_unescape_simple(attrs.substr(q, qe - q));
                            if (!href.empty()) cell_stack.back()->hrefs.push_back(href);
                        }
                    }
                }
            }
        } else {
            std::size_t next = html.find('<', i);
            if (next == std::string::npos) next = html.size();
            std::string text = decode_entities(html.substr(i, next - i));
            if (!cell_stack.empty()) cell_stack.back()->text += text;
            i = next;
        }
    }
    return root;
}

}  // namespace

// ---------------- bencode API ----------------

std::string sha1_hex(const std::string& data) {
    std::string raw = sha1_raw(data);
    return hex_bytes(reinterpret_cast<const unsigned char*>(raw.data()), raw.size());
}
std::string sha256_hex(const std::string& data) {
    std::string raw = sha256_raw(data);
    return hex_bytes(reinterpret_cast<const unsigned char*>(raw.data()), raw.size());
}

std::pair<BValue, std::size_t> bdecode(const std::string& data, std::size_t pos, int depth) {
    std::size_t p = pos;
    BValue value = decode_value(data, p, depth);
    return {std::move(value), p};
}

std::size_t bdecode_skip(const std::string& data, std::size_t pos, int depth) {
    std::size_t p = pos;
    skip_value(data, p, depth);
    return p;
}

namespace {

void encode_value(const BValue& value, std::string& out) {
    if (value.is_bytes()) {
        out += std::to_string(value.as_bytes().size());
        out.push_back(':');
        out += value.as_bytes();
    } else if (value.is_int()) {
        out.push_back('i');
        out += std::to_string(value.as_int());
        out.push_back('e');
    } else if (value.is_list()) {
        out.push_back('l');
        for (const auto& element : value.as_list()) encode_value(element, out);
        out.push_back('e');
    } else if (value.is_dict()) {
        out.push_back('d');
        // std::map 按键字节序升序, 与解码域对称; 键恒为 bytes(解码字典键)。
        for (const auto& [key, element] : value.as_dict()) {
            out += std::to_string(key.size());
            out.push_back(':');
            out += key;
            encode_value(element, out);
        }
        out.push_back('e');
    } else {
        throw BencodeError("bencode 不支持的类型");
    }
}

}  // namespace

std::string bencode(const BValue& value) {
    std::string out;
    encode_value(value, out);
    return out;
}

std::pair<std::size_t, std::size_t> info_span(const std::string& data) {
    if (data.empty() || data[0] != 'd') throw BencodeError("顶层不是字典");
    std::size_t pos = 1;
    while (true) {
        if (pos >= data.size()) throw BencodeError("顶层字典未闭合");
        if (data[pos] == 'e') throw BencodeError("顶层字典没有 info 键");
        if (!is_digit(data[pos])) throw BencodeError("字典键必须是字节串");
        std::string key = read_bytes(data, pos);
        std::size_t start = pos;
        skip_value(data, pos, 1);
        if (key == "info") return {start, pos};
    }
}

InfohashResult compute_infohashes(const std::string& data) {
    auto [start, end] = info_span(data);
    std::string span = data.substr(start, end - start);
    std::size_t pos = 0;
    BValue info = decode_value(span, pos, 0);
    if (!info.is_dict()) throw BencodeError("info 不是字典");
    InfohashResult out;
    out.v1 = sha1_hex(span);
    out.v2 = sha256_hex(span);
    out.info = std::move(info);
    return out;
}

std::string torrent_display_name(const BValue& info) {
    if (!info.is_dict()) return "";
    const auto& dict = info.as_dict();
    auto it = dict.find("name");
    if (it == dict.end() || !it->second.is_bytes()) return "";
    return utf8_replace(it->second.as_bytes());
}

// ---------------- parse pure functions ----------------

std::optional<long long> parse_size(const std::string& text) {
    static const std::regex re(R"(([\d.,]+)\s*([A-Za-z]+))");
    std::smatch m;
    if (!std::regex_search(text, m, re)) return std::nullopt;
    std::string num = m[1].str();
    num.erase(std::remove(num.begin(), num.end(), ','), num.end());
    double value = 0.0;
    try { value = std::stod(num); } catch (...) { return std::nullopt; }
    std::string unit = m[2].str();
    std::transform(unit.begin(), unit.end(), unit.begin(), [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    long long mult = 0;
    if (unit == "B") mult = 1;
    else if (unit == "KB" || unit == "KIB") mult = 1024LL;
    else if (unit == "MB" || unit == "MIB") mult = 1024LL * 1024;
    else if (unit == "GB" || unit == "GIB") mult = 1024LL * 1024 * 1024;
    else if (unit == "TB" || unit == "TIB") mult = 1024LL * 1024 * 1024 * 1024;
    else if (unit == "PB" || unit == "PIB") mult = 1024LL * 1024 * 1024 * 1024 * 1024;
    else return std::nullopt;
    return static_cast<long long>(value * static_cast<double>(mult));
}

std::optional<long long> parse_duration(const std::string& text) {
    if (text.empty()) return std::nullopt;
    std::string t = text;
    auto ltrim = [&]() { while (!t.empty() && std::isspace(static_cast<unsigned char>(t.front()))) t.erase(t.begin()); };
    auto rtrim = [&]() { while (!t.empty() && std::isspace(static_cast<unsigned char>(t.back()))) t.pop_back(); };
    ltrim(); rtrim();
    if (t.empty()) return std::nullopt;
    long long days = 0;
    static const std::regex day_re(R"(^(\d+)\s*(?:天|d|D)\s*)");
    std::smatch dm;
    if (std::regex_search(t, dm, day_re)) {
        days = std::stoll(dm[1].str());
        t = t.substr(static_cast<std::size_t>(dm.length()));
    }
    if (t.empty()) return days > 0 ? std::optional<long long>(days * 86400) : std::nullopt;
    static const std::regex digits_re(R"(^[\d:.\s]+$)");
    if (!std::regex_match(t, digits_re)) return std::nullopt;
    std::vector<std::string> parts;
    std::size_t start = 0;
    while (true) {
        std::size_t p = t.find(':', start);
        parts.push_back(t.substr(start, p == std::string::npos ? std::string::npos : p - start));
        if (p == std::string::npos) break;
        start = p + 1;
    }
    if (parts.size() > 3 || parts.size() < 2) return std::nullopt;
    std::vector<long long> nums;
    for (auto part : parts) {
        while (!part.empty() && std::isspace(static_cast<unsigned char>(part.front()))) part.erase(part.begin());
        while (!part.empty() && std::isspace(static_cast<unsigned char>(part.back()))) part.pop_back();
        if (part.empty() || !std::all_of(part.begin(), part.end(), [](unsigned char c) { return std::isdigit(c); })) return std::nullopt;
        try { nums.push_back(std::stoll(part)); } catch (...) { return std::nullopt; }
    }
    while (nums.size() < 3) nums.insert(nums.begin(), 0);
    long long h = nums[nums.size() - 3], m = nums[nums.size() - 2], s = nums[nums.size() - 1];
    return days * 86400 + h * 3600 + m * 60 + s;
}

std::optional<double> parse_ratio(const std::string& text) {
    static const std::regex re(R"(-?[\d.]+)");
    std::smatch m;
    if (!std::regex_search(text, m, re)) return std::nullopt;
    std::string num = m[0].str();
    std::size_t dots = std::count(num.begin(), num.end(), '.');
    if (dots > 1) return std::nullopt;
    try { return std::stod(num); } catch (...) { return std::nullopt; }
}

std::optional<std::string> parse_datetime(const std::string& text) {
    std::string t = text;
    while (!t.empty() && std::isspace(static_cast<unsigned char>(t.front()))) t.erase(t.begin());
    while (!t.empty() && std::isspace(static_cast<unsigned char>(t.back()))) t.pop_back();
    if (t.empty()) return std::nullopt;
    int y = 0, mo = 0, d = 0, h = 0, mi = 0, s = 0;
    int matched = 0;
    if (std::sscanf(t.c_str(), "%4d-%2d-%2d %2d:%2d:%2d%n", &y, &mo, &d, &h, &mi, &s, &matched) == 6 && matched == static_cast<int>(t.size())) {
        // ok
    } else if (std::sscanf(t.c_str(), "%4d-%2d-%2d %2d:%2d%n", &y, &mo, &d, &h, &mi, &matched) == 5 && matched == static_cast<int>(t.size())) {
        s = 0;
    } else if (std::sscanf(t.c_str(), "%4d-%2d-%2d%n", &y, &mo, &d, &matched) == 3 && matched == static_cast<int>(t.size())) {
        h = mi = s = 0;
    } else {
        return std::nullopt;
    }
    static const int mdays[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (mo < 1 || mo > 12) return std::nullopt;
    bool leap = (y % 4 == 0 && y % 100 != 0) || (y % 400 == 0);
    int dim = mdays[mo - 1] + (mo == 2 && leap ? 1 : 0);
    if (d < 1 || d > dim || h < 0 || h > 23 || mi < 0 || mi > 59 || s < 0 || s > 59) return std::nullopt;
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%04d-%02d-%02d %02d:%02d:%02d", y, mo, d, h, mi, s);
    return std::string(buf);
}

std::string cell_text(const Cell& cell) {
    std::string raw = cell.text;
    std::string out;
    bool pending_space = false;
    for (unsigned char c : raw) {
        if (std::isspace(c)) {
            if (!out.empty()) pending_space = true;
        } else {
            if (pending_space) { out.push_back(' '); pending_space = false; }
            out.push_back(static_cast<char>(c));
        }
    }
    return out;
}

std::vector<Row> flat_rows(const std::vector<Row>& rows) {
    std::vector<Row> out;
    std::function<void(const std::vector<Row>&)> walk;
    walk = [&](const std::vector<Row>& list) {
        for (const auto& row : list) {
            bool leaf = true;
            for (const auto& c : row.cells) if (!c.rows.empty()) { leaf = false; break; }
            if (leaf) out.push_back(row);
            for (const auto& c : row.cells) walk(c.rows);
        }
    };
    walk(rows);
    return out;
}

Table extract_table(const std::string& html, const std::string& header_key, std::size_t header_column) {
    auto rows = flat_rows(parse_html_rows(html));
    Table table;
    std::size_t start = rows.size();
    for (std::size_t i = 0; i < rows.size(); ++i) {
        if (rows[i].cells.size() > header_column && cell_text(rows[i].cells[header_column]) == header_key) {
            for (const auto& c : rows[i].cells) table.columns.push_back(cell_text(c));
            start = i;
            break;
        }
    }
    if (start == rows.size()) return Table{};
    for (std::size_t i = start + 1; i < rows.size(); ++i) table.rows.push_back(rows[i]);
    return table;
}

int column_index(const std::vector<std::string>& columns, const std::string& key) {
    for (std::size_t i = 0; i < columns.size(); ++i) if (columns[i] == key) return static_cast<int>(i);
    return -1;
}

bool has_next_page(const std::string& html, const std::string& page_file) {
    std::string esc;
    for (char c : page_file) {
        if (std::string(".^$|()[]{}*+?\\").find(c) != std::string::npos) esc.push_back('\\');
        esc.push_back(c);
    }
    std::regex re(R"(<a[^>]+href="[^"]*)" + esc + R"([^"]*"[^>]*>\s*(?:<b>)?\s*下一页)", std::regex::icase);
    return std::regex_search(html, re);
}

std::optional<std::pair<int, int>> page_bounds(const std::string& html) {
    std::string normalized = html;
    const std::string nbsp = "&nbsp;";
    std::size_t p = 0;
    while ((p = normalized.find(nbsp, p)) != std::string::npos) {
        normalized.replace(p, nbsp.size(), " ");
        p += 1;
    }
    static const std::regex re(R"((\d+)\s*-\s*(\d+)\s*</b>)");
    std::smatch m;
    if (!std::regex_search(normalized, m, re)) return std::nullopt;
    return std::make_pair(std::stoi(m[1].str()), std::stoi(m[2].str()));
}

std::optional<std::pair<int, int>> page_javascript_marks(const std::string& html) {
    static const std::regex max_re(R"(var\s+maxpage\s*=\s*(\d+))");
    static const std::regex cur_re(R"(var\s+currentpage\s*=\s*(\d+))");
    std::smatch mm, cm;
    if (!std::regex_search(html, mm, max_re) && !std::regex_search(html, cm, cur_re)) return std::nullopt;
    return std::make_pair(std::regex_search(html, mm, max_re) ? std::stoi(mm[1].str()) : 0,
                          std::regex_search(html, cm, cur_re) ? std::stoi(cm[1].str()) : 0);
}

OrderViolation order_violations(const std::vector<std::optional<double>>& values) {
    OrderViolation ov;
    ov.total = static_cast<int>(values.size());
    std::vector<double> seq;
    for (const auto& v : values) if (v.has_value()) seq.push_back(*v);
    ov.comparable = static_cast<int>(seq.size());
    ov.insufficient = ov.comparable < 2;
    if (seq.size() < 2) return ov;
    std::string dir;
    for (std::size_t i = 0; i + 1 < seq.size(); ++i) {
        if (seq[i] > seq[i + 1]) { dir = "desc"; break; }
        if (seq[i] < seq[i + 1]) { dir = "asc"; break; }
    }
    if (dir.empty()) return ov;
    ov.direction = dir;
    for (std::size_t i = 0; i + 1 < seq.size(); ++i) {
        bool violated = dir == "desc" ? seq[i] < seq[i + 1] : seq[i] > seq[i + 1];
        if (violated) {
            ++ov.inversions;
            if (ov.first_at < 0) ov.first_at = static_cast<int>(i + 1);
        }
    }
    ov.ok = ov.inversions == 0;
    return ov;
}

bool cross_page_violation(const std::vector<std::optional<double>>& prev,
                          const std::vector<std::optional<double>>& cur, const std::string& direction) {
    std::vector<double> p, c;
    for (const auto& v : prev) if (v) p.push_back(*v);
    for (const auto& v : cur) if (v) c.push_back(*v);
    if (p.empty() || c.empty()) return false;
    if (direction == "desc") return *std::max_element(c.begin(), c.end()) > *std::min_element(p.begin(), p.end());
    if (direction == "asc") return *std::min_element(c.begin(), c.end()) < *std::max_element(p.begin(), p.end());
    return false;
}

}  // namespace auto_qb::hr