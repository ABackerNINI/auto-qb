#pragma once

#include <string>
#include <string_view>
#include <vector>

#include "auto_qb/contracts/web_ports.hpp"

namespace auto_qb::contracts {

// 模块配置段认领声明（只读）: Python Module.name / Module.sections() 的 C++ 对应物。
// 模块以静态 config_claim() 声明自身模块名与消费的配置顶层段; 组合根按装配顺序聚合为
// section -> [模块名] 数组, 供 /api/config/schema levels.claimed_sections 排障对照。
// C++ 模块边界与 Python 不同: 名称用 C++ 模块名（见 ARCHITECTURE.md 模块清单）。
struct ConfigClaim {
    std::string_view name;
    std::vector<std::string_view> sections;
};

// 按调用顺序追加认领: 同段多模块按认领顺序追加到该段的模块名数组（不覆盖已有项）。
void append_config_claims(WebJson& claimed, const ConfigClaim& claim);

// 纯函数聚合: 返回 section -> [模块名] 对象（键按首次出现顺序, 数组按认领顺序）。
WebJson aggregate_config_claims(const std::vector<ConfigClaim>& claims);

}  // namespace auto_qb::contracts
