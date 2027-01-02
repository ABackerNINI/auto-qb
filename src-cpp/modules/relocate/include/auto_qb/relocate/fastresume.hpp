#pragma once

#include <optional>
#include <string>
#include <vector>

#include "auto_qb/hr/bencode.hpp"

namespace auto_qb::relocate::fr {

// 窄文件 IO 端口: 生产接 std::filesystem 实现, 测试注入内存 FakeFs 建模 .fastresume 字节。
// 只暴露 fastresume 改写需要的最小面, 不读 state.json / 不碰 qB API。
class FastresumeFsPort {
public:
    virtual ~FastresumeFsPort() = default;
    virtual bool exists(const std::string& path) const = 0;
    virtual std::optional<std::string> read(const std::string& path) const = 0;
    // tmp + replace 原子写(失败清理临时文件); error 回填失败原因。
    virtual bool write_atomic(const std::string& path, const std::string& bytes, std::string& error) = 0;
    // 目录下文件名清单(用于定位/兜底扫描); 目录不存在返回空。
    virtual std::vector<std::string> list_names(const std::string& dir) const = 0;
};

// infohash 白名单: v1=40 hex, v2=64 hex(sha256); 拒绝非 hex/越长度, 防路径穿越拼接到文件名。
bool valid_infohash(const std::string& hash);

// 生产 std::filesystem 实现: exists/read/write_atomic(tmp+replace)/list_names。
class LocalFastresumeFs final : public FastresumeFsPort {
public:
    bool exists(const std::string& path) const override;
    std::optional<std::string> read(const std::string& path) const override;
    bool write_atomic(const std::string& path, const std::string& bytes, std::string& error) override;
    std::vector<std::string> list_names(const std::string& dir) const override;
};

// 逐键三态回执(对齐 Python fastresume.RewriteOutcome; 键缺席不进任何一档)。
struct RewriteOutcome {
    std::vector<std::string> rewritten;
    std::vector<std::string> already;
    std::vector<std::string> unmatched;
    bool any() const { return !rewritten.empty(); }
};

// 单成员一步到位回执: written / unchanged / not_found / error。
struct RetargetReport {
    std::string status;
    std::string path;
    RewriteOutcome outcome;
    std::string error;
};

// 纯字符串跨平台路径解析(对齐 Python fastresume._split_absolute/_resolve_relative/
// profile_base_of; 不依赖 std::filesystem, 测试在 Linux CI 以 Windows 形态路径为样本)。

// BT_backup 目录 -> qB profile basePath(上两级); 形态不足/非绝对 -> ""(相对键照旧跳过)。
std::string profile_base_of(const std::string& backup_dir);

// 相对形态键按 base(profile basePath)解析成绝对形态; 越根/无法解析 -> ""。
std::string resolve_relative(const std::string& rel, const std::string& base);

// 双键前缀改写(纯函数, 不改入参结构): save_path + qBt-savePath(+qBt-downloadPath 在场时)。
// 绝对形态走前缀边界替换; 相对形态在 profile_base 在场时先解析成绝对形态再进管道,
// 解析失败/越根保守跳过; profile_base 空 = 相对键一律跳过(N10 原口径)。
// old/new 空或等值抛 BencodeError(fail-fast 调用方契约错误)。
RewriteOutcome rewrite_save_paths(hr::BValue& dict, const std::string& old_root,
                                  const std::string& new_root, const std::string& profile_base = "");

// 定位 -> 读 -> 改写 -> 往返自校验 -> .bak 备份 -> 原子写。
// 定位不到 not_found; 无键改写 unchanged(不落盘不建 .bak, 幂等重放零副作用); 坏样本 error
// 且磁盘零触碰(N6: 坏 bencode 绝不回写)。
RetargetReport retarget(const std::string& backup_dir, const std::string& hash_v1, const std::string& hash_v2,
                        const std::string& old_root, const std::string& new_root, FastresumeFsPort& fs);

}  // namespace auto_qb::relocate::fr
