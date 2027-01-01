#pragma once

#include <filesystem>
#include <string>

#include "auto_qb/hr/model.hpp"

namespace auto_qb::hr {

// shared_dir 非空取 shared_dir，否则 data_dir；去尾斜杠后拼 "hr"（兼容现有 auto-qb-data 布局）。
std::filesystem::path hr_dir(const std::string& data_dir, const std::string& shared_dir = "");

// 站点 ID 白名单：仅 [A-Za-z0-9_-]{1,64}，禁止路径分隔符、"."/".."、空字节、盘符与空格。
bool valid_hr_site_id(const std::string& site);

struct HrReadResult {
    HrSiteData data;
    bool found = false;
    bool corrupt = false;
    std::string error;
};

class HrSiteStore {
public:
    HrSiteStore(std::string base_dir, std::string site);

    const std::filesystem::path& dir() const { return dir_; }
    const std::string& site() const { return site_; }
    std::filesystem::path path() const;
    std::filesystem::path backup_path() const;
    std::filesystem::path lock_path() const;

    // 无锁只读；坏文件/非 JSON/根非字典/版本不兼容时保守回空并带诊断，不覆盖原文件。
    HrReadResult read() const;
    // 原子写盘；自动创建目录；若已有不同版本数据/锁被占用/revision 冲突则拒绝并返回 false。
    // 锁目录 <site>.lock 内含 owner.json(pid/instance/ts)；超时陈旧锁会被回收。
    bool write(HrSiteData& data, double now, const std::string& writer_instance = "");
    // 波前探测锁是否被其它实例持有（陈旧锁按 kHrLockStaleSeconds 回收）；持锁则本轮直接让位。
    bool locked_by_other(double now) const;
    // 最近一次 write/读失败/只读退化诊断（成功写入后清空）。
    const std::string& last_error() const { return last_error_; }

private:
    std::filesystem::path dir_;
    std::string site_;
    bool valid_site_ = false;
    std::string last_error_;
};

// 超过该时长（秒）未释放的站点锁视为陈旧锁并回收。
constexpr double kHrLockStaleSeconds = 300.0;

}  // namespace auto_qb::hr