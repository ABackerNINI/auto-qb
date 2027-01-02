#include "auto_qb/relocate/fastresume.hpp"
#include "auto_qb/platform/fs.hpp"

#include <cctype>
#include <cerrno>
#include <cstring>
#include <fstream>
#include <filesystem>
#include <set>
#include <system_error>
#ifndef _WIN32
#include <fcntl.h>
#include <unistd.h>
#endif

namespace auto_qb::relocate::fr {

bool valid_infohash(const std::string& hash) {
    if (hash.size() != 40 && hash.size() != 64) return false;
    for (const char c : hash) {
        const bool hex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
        if (!hex) return false;
    }
    return true;
}

namespace {

// replace 后尽力 fsync 父目录(POSIX): 目录项落盘; 失败不致命。Windows 目录元数据由
// MOVEFILE_WRITE_THROUGH 覆盖, 无独立目录 fsync 接口。
void sync_parent_dir(const std::string& path) {
#ifdef _WIN32
    (void)path;
#else
    const std::filesystem::path parent = std::filesystem::path(path).parent_path();
    if (parent.empty()) return;
    const int fd = ::open(parent.c_str(), O_RDONLY | O_DIRECTORY);
    if (fd < 0) return;
    ::fsync(fd);
    ::close(fd);
#endif
}

}  // namespace

namespace {

constexpr const char* kSavePath = "save_path";
constexpr const char* kQbtSave = "qBt-savePath";
constexpr const char* kQbtDownload = "qBt-downloadPath";

std::string flip_seps(const std::string& p) {
    std::string out = p;
    if (out.find('\\') != std::string::npos) {
        for (char& c : out) {
            if (c == '\\') c = '/';
        }
        return out;
    }
    for (char& c : out) {
        if (c == '/') c = '\\';
    }
    return out;
}

// 前缀边界: 等值或后随分隔符, 防 R:\data 误吞 R:\database。
bool prefix_match(const std::string& value, const std::string& prefix) {
    if (value.rfind(prefix, 0) != 0) return false;
    if (value.size() == prefix.size()) return true;
    const char n = value[prefix.size()];
    return n == '\\' || n == '/';
}

// (旧根变体, 新根同风味转写) 对, 覆盖反斜杠/正斜杠两种键值写法; 等值对剔除。
std::vector<std::pair<std::string, std::string>> rewrite_pairs(const std::string& old_root,
                                                              const std::string& new_root) {
    std::vector<std::pair<std::string, std::string>> pairs;
    std::set<std::string> seen;
    for (const std::string& old_variant : {old_root, flip_seps(old_root)}) {
        if (!seen.insert(old_variant).second) continue;
        std::string new_variant = new_root;
        if (old_variant.find('\\') != std::string::npos) {
            for (char& c : new_variant) {
                if (c == '/') c = '\\';
            }
        } else {
            for (char& c : new_variant) {
                if (c == '\\') c = '/';
            }
        }
        if (old_variant != new_variant) pairs.emplace_back(old_variant, new_variant);
    }
    return pairs;
}

// 绝对路径根形态拆解(对齐 Python _split_absolute): 盘符 / UNC / POSIX 根; 非绝对 -> none。
struct AbsParts {
    std::string root;   // 不含尾分隔符(盘符 "C:"、UNC "\\host\share"、POSIX "")
    std::string sep;    // 根分隔符(盘符/UNC "\\"、POSIX "/")
    std::vector<std::string> segs;
};

std::optional<AbsParts> split_absolute(const std::string& p) {
    if (p.empty()) return std::nullopt;
    auto split_both = [](const std::string& s) {
        std::vector<std::string> out;
        std::string cur;
        for (const char c : s) {
            if (c == '\\' || c == '/') {
                if (!cur.empty()) { out.push_back(cur); cur.clear(); }
            } else {
                cur.push_back(c);
            }
        }
        if (!cur.empty()) out.push_back(cur);
        return out;
    };
    if (p.size() >= 2 && p[0] == '\\' && p[1] == '\\') {  // UNC: \\host\share\...
        const std::vector<std::string> segs = split_both(p.substr(2));
        if (segs.size() < 2) return std::nullopt;
        const std::string unc_root = std::string(2, '\\') + segs[0] + "\\" + segs[1];
        return AbsParts{unc_root, "\\", std::vector<std::string>(segs.begin() + 2, segs.end())};
    }
    if (p.size() >= 2 && p[1] == ':' && std::isalpha(static_cast<unsigned char>(p[0]))) {
        return AbsParts{p.substr(0, 2), "\\", split_both(p.substr(2))};
    }
    if (p[0] == '/') {  // POSIX 绝对: 反斜杠是合法文件名字符, 只按 / 切
        std::vector<std::string> segs;
        std::string cur;
        for (const char c : p.substr(1)) {
            if (c == '/') {
                if (!cur.empty()) { segs.push_back(cur); cur.clear(); }
            } else {
                cur.push_back(c);
            }
        }
        if (!cur.empty()) segs.push_back(cur);
        return AbsParts{"", "/", std::move(segs)};
    }
    return std::nullopt;
}

// 相对形态判定(对齐 Python _relative_form): 无盘符头且不以分隔符开头。
bool is_relative_form(const std::string& v) {
    if (v.empty()) return false;
    if (v.size() >= 2 && v[1] == ':' && std::isalpha(static_cast<unsigned char>(v[0]))) return false;
    return v[0] != '\\' && v[0] != '/';
}

std::string join_with(const std::string& sep, const std::vector<std::string>& segs) {
    std::string out;
    for (std::size_t i = 0; i < segs.size(); ++i) {
        if (i) out += sep;
        out += segs[i];
    }
    return out;
}

bool equal_value(const hr::BValue& a, const hr::BValue& b) {
    if (a.value.index() != b.value.index()) return false;
    if (a.is_bytes()) return a.as_bytes() == b.as_bytes();
    if (a.is_int()) return a.as_int() == b.as_int();
    if (a.is_list()) {
        const auto& la = a.as_list();
        const auto& lb = b.as_list();
        if (la.size() != lb.size()) return false;
        for (std::size_t i = 0; i < la.size(); ++i) {
            if (!equal_value(la[i], lb[i])) return false;
        }
        return true;
    }
    if (a.is_dict()) {
        const auto& da = a.as_dict();
        const auto& db = b.as_dict();
        if (da.size() != db.size()) return false;
        for (const auto& [key, va] : da) {
            const auto it = db.find(key);
            if (it == db.end() || !equal_value(va, it->second)) return false;
        }
        return true;
    }
    return false;
}

std::string join_path(const std::string& dir, const std::string& name) {
    if (dir.empty()) return name;
    if (dir.back() == '/' || dir.back() == '\\') return dir + name;
    return dir + "/" + name;
}

std::string to_lower(const std::string& s) {
    std::string out;
    out.reserve(s.size());
    for (const char c : s) out += static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return out;
}

// 后缀匹配: Windows 对齐 Python glob normcase(大小写不敏感); POSIX 保持大小写敏感。
bool ends_with_suffix(const std::string& name, const std::string& suffix) {
    if (name.size() <= suffix.size()) return false;
    const std::string tail = name.substr(name.size() - suffix.size());
#ifdef _WIN32
    return to_lower(tail) == to_lower(suffix);
#else
    return tail == suffix;
#endif
}

}  // namespace

std::string resolve_relative(const std::string& rel, const std::string& base) {
    const auto parts = split_absolute(base);
    if (!parts) return "";
    std::vector<std::string> out = parts->segs;
    // rel 两种分隔符统一收进切段; "." / 空段丢弃, ".." 上弹, 越根 -> ""。
    std::string rel_norm;
    rel_norm.reserve(rel.size());
    for (const char c : rel) rel_norm += (c == '\\') ? '/' : c;
    std::string cur;
    for (std::size_t i = 0; i <= rel_norm.size(); ++i) {
        if (i == rel_norm.size() || rel_norm[i] == '/') {
            const std::string seg = cur;
            cur.clear();
            if (seg.empty() || seg == ".") continue;
            if (seg == "..") {
                if (out.empty()) return "";  // 越出根: 保守无法解析
                out.pop_back();
                continue;
            }
            out.push_back(seg);
        } else {
            cur.push_back(rel_norm[i]);
        }
    }
    if (out.empty()) return parts->root + parts->sep;
    return parts->root + parts->sep + join_with(parts->sep, out);
}

std::string profile_base_of(const std::string& backup_dir) {
    const auto parts = split_absolute(backup_dir);
    if (!parts || parts->segs.size() < 2) return "";
    const std::string sep = parts->root.empty() ? "/" : "\\";
    std::vector<std::string> base_segs(parts->segs.begin(), parts->segs.end() - 2);
    if (base_segs.empty()) return parts->root;
    return parts->root + sep + join_with(sep, base_segs);
}

RewriteOutcome rewrite_save_paths(hr::BValue& dict, const std::string& old_root,
                                  const std::string& new_root, const std::string& profile_base) {
    if (old_root.empty() || new_root.empty()) throw hr::BencodeError("old_root/new_root 不能为空");
    if (old_root == new_root) throw hr::BencodeError("old_root == new_root, 无改写差异");
    if (!dict.is_dict()) throw hr::BencodeError("fastresume 顶层不是字典");

    const auto pairs = rewrite_pairs(old_root, new_root);
    std::vector<std::string> new_prefixes;
    for (const auto& [_, nv] : pairs) new_prefixes.push_back(nv);

    RewriteOutcome outcome;
    auto& d = dict.as_dict();
    for (const char* key : {kSavePath, kQbtSave, kQbtDownload}) {
        const auto it = d.find(key);
        if (it == d.end() || !it->second.is_bytes()) continue;
        const std::string v = it->second.as_bytes();
        std::string work = v;
        // 相对形态(便携 profile 同盘相对化): 闸口对齐 Python _relative_form(空串不算相对);
        // profile_base 在场时先解析成绝对形态再进管道; 越根/解析失败保守落 unmatched,
        // 不猜路径; profile_base 空 = 相对键照旧跳过(N10)。
        if (is_relative_form(work)) {
            if (profile_base.empty()) {
                outcome.unmatched.emplace_back(key);
                continue;
            }
            const std::string resolved = resolve_relative(work, profile_base);
            if (resolved.empty()) {
                outcome.unmatched.emplace_back(key);
                continue;
            }
            work = resolved;
        }
        bool new_hit = false;
        for (const auto& np : new_prefixes) {
            if (prefix_match(work, np)) {
                new_hit = true;
                break;
            }
        }
        std::optional<std::pair<std::string, std::string>> old_hit;
        for (const auto& pair : pairs) {
            if (prefix_match(work, pair.first)) {
                old_hit = pair;
                break;
            }
        }
        if (old_hit) {
            const auto& [ov, nv] = *old_hit;
            const std::string product = nv + work.substr(ov.size());
            // 产物==原值, 或嵌套 old<new(旧根是新根前缀, 值已在新根内) => already 幂等跳过。
            if (product == work || (new_hit && prefix_match(nv, ov))) {
                outcome.already.emplace_back(key);
                continue;
            }
            it->second = hr::BValue(product);
            outcome.rewritten.emplace_back(key);
            continue;
        }
        if (new_hit) {
            outcome.already.emplace_back(key);
        } else {
            outcome.unmatched.emplace_back(key);
        }
    }
    return outcome;
}

RetargetReport retarget(const std::string& backup_dir, const std::string& hash_v1,
                        const std::string& hash_v2, const std::string& old_root,
                        const std::string& new_root, FastresumeFsPort& fs) {
    RetargetReport report;
    if (backup_dir.empty() || (hash_v1.empty() && hash_v2.empty())) {
        report.status = "not_found";
        return report;
    }

    // 白名单过滤: 非 hex/越长度 hash 不参与文件名拼接, 防路径穿越。
    std::vector<std::string> hashes;
    for (const std::string& h : {hash_v1, hash_v2}) {
        if (valid_infohash(h)) hashes.push_back(h);
    }
    if (hashes.empty()) {
        report.status = "not_found";
        report.error = "infohash 未过白名单";
        return report;
    }

    std::string found;
    for (const std::string& h : hashes) {
        const std::string cand = join_path(backup_dir, h + ".fastresume");
        if (fs.exists(cand)) {
            found = cand;
            break;
        }
    }
    // 兜底一: 扫目录 *.fastresume, 文件名 stem 与白名单 hash 直接匹配(等价直查口径)。
    if (found.empty()) {
        const std::set<std::string> wanted(hashes.begin(), hashes.end());
        for (const std::string& name : fs.list_names(backup_dir)) {
            const std::string suffix = ".fastresume";
            if (name.size() <= suffix.size()) continue;
            if (name.compare(name.size() - suffix.size(), suffix.size(), suffix) != 0) continue;
            const std::string stem = name.substr(0, name.size() - suffix.size());
            if (wanted.count(stem)) {
                found = join_path(backup_dir, name);
                break;
            }
        }
    }
    // 兜底二: 混合/v2 命名不定, 扫 *.torrent 现算 infohash 比对白名单(对齐 Python
    // locate_fastresume): 坏 .torrent/读失败跳过不挡匹配; 命中取同名 .fastresume,
    // .fastresume 缺位则继续扫(不猜命名)。
    if (found.empty()) {
        const std::string want1 = to_lower(hash_v1);
        const std::string want2 = to_lower(hash_v2);
        for (const std::string& name : fs.list_names(backup_dir)) {
            const std::string suffix = ".torrent";
            if (!ends_with_suffix(name, suffix)) continue;
            const auto bytes = fs.read(join_path(backup_dir, name));
            if (!bytes) continue;
            std::string v1, v2;
            try {
                const auto ih = hr::compute_infohashes(*bytes);
                v1 = ih.v1;
                v2 = ih.v2;
            } catch (const std::exception&) {
                continue;  // 坏 .torrent 不属于目标种子, 跳过
            }
            const bool hit = (!want1.empty() && to_lower(v1) == want1) ||
                             (!want2.empty() && to_lower(v2) == want2);
            if (!hit) continue;
            const std::string stem = name.substr(0, name.size() - suffix.size());
            const std::string cand = join_path(backup_dir, stem + ".fastresume");
            if (fs.exists(cand)) {
                found = cand;
                break;
            }
        }
    }
    if (found.empty()) {
        report.status = "not_found";
        return report;
    }

    const auto original = fs.read(found);
    if (!original) {
        report.status = "error";
        report.path = found;
        report.error = "读取 .fastresume 失败";
        return report;
    }

    hr::BValue val;
    try {
        const auto [decoded, pos] = hr::bdecode(*original);
        if (pos != original->size()) {
            report.status = "error";
            report.path = found;
            report.error = "解码后尾部残留, 按坏文件拒收";
            return report;
        }
        if (!decoded.is_dict()) {
            report.status = "error";
            report.path = found;
            report.error = "顶层不是字典, 按坏文件拒收";
            return report;
        }
        val = decoded;
    } catch (const std::exception& e) {
        report.status = "error";
        report.path = found;
        report.error = std::string("bdecode 失败: ") + e.what();
        return report;
    }

    RewriteOutcome outcome;
    try {
        outcome = rewrite_save_paths(val, old_root, new_root, profile_base_of(backup_dir));
    } catch (const std::exception& e) {
        report.status = "error";
        report.path = found;
        report.error = std::string("改写失败: ") + e.what();
        return report;
    }

    if (!outcome.any()) {
        report.status = "unchanged";
        report.path = found;
        report.outcome = std::move(outcome);
        return report;
    }

    // 往返自校验: 重编码再解码必须逐键一致, 不过绝不落盘(N6 保命)。
    const std::string payload = hr::bencode(val);
    try {
        const auto [back, pos] = hr::bdecode(payload);
        if (pos != payload.size() || !back.is_dict() || !equal_value(back, val)) {
            report.status = "error";
            report.path = found;
            report.error = "往返自校验失败, 拒绝落盘";
            return report;
        }
    } catch (const std::exception& e) {
        report.status = "error";
        report.path = found;
        report.error = std::string("往返自校验失败: ") + e.what();
        return report;
    }

    // 现存文件先备 .bak(qB 扫描只认 *.fastresume 后缀, .bak 天然忽略)。
    const std::string backup = found + ".bak";
    std::string bak_error;
    if (!fs.write_atomic(backup, *original, bak_error)) {
        report.status = "error";
        report.path = found;
        report.error = "备份 .bak 失败: " + bak_error;
        return report;
    }

    std::string write_error;
    if (!fs.write_atomic(found, payload, write_error)) {
        report.status = "error";
        report.path = found;
        report.error = "原子写失败: " + write_error;
        return report;
    }

    report.status = "written";
    report.path = found;
    report.outcome = std::move(outcome);
    return report;
}

// ---------------------------------------------------------------- LocalFastresumeFs

bool LocalFastresumeFs::exists(const std::string& path) const {
    if (path.empty()) return false;
    std::error_code ec;
    return std::filesystem::exists(path, ec);
}

std::optional<std::string> LocalFastresumeFs::read(const std::string& path) const {
    if (path.empty()) return std::nullopt;
    std::ifstream in(path, std::ios::binary);
    if (!in) return std::nullopt;
    std::string data((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    return data;
}

bool LocalFastresumeFs::write_atomic(const std::string& path, const std::string& bytes,
                                     std::string& error) {
    if (path.empty()) { error = "路径为空"; return false; }
    try {
        // 原子写: tmp 落盘后 fsync/FlushFileBuffers, 再 replace(平台层 durability 语义)。
        platform::atomic_write_file(path, bytes);
        sync_parent_dir(path);  // 尽力 fsync 父目录, 失败不致命。
        return true;
    } catch (const std::exception& e) {
        error = e.what();
        return false;
    }
}

std::vector<std::string> LocalFastresumeFs::list_names(const std::string& dir) const {
    std::vector<std::string> out;
    if (dir.empty()) return out;
    std::error_code ec;
    std::filesystem::directory_iterator it(dir, std::filesystem::directory_options::skip_permission_denied, ec);
    if (ec) return out;
    for (const auto& entry : it) {
        out.push_back(entry.path().filename().string());
    }
    return out;
}

}  // namespace auto_qb::relocate::fr
