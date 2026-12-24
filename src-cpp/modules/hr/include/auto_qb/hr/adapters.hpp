#pragma once

#include <map>
#include <memory>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/hr/model.hpp"

namespace auto_qb::hr {

struct ParsedScope {
    std::string scope;
    std::vector<HrEntry> entries;
    bool has_next = false;
    bool header_found = false;
    double missing_field_rate = 0.0;
    int row_count = 0;
};

struct HrAdapterConfig {
    std::string site;
    std::string hr_page_url;
    std::string download_path;
    std::string page_param = "page";
    std::vector<std::string> scopes = {"A", "B", "C", "D"};
};

class HrAdapter {
public:
    virtual ~HrAdapter() = default;
    virtual std::string adapter_name() const = 0;
    virtual std::string page_url(const std::string& scope, int page = 1) const = 0;
    virtual std::string download_url(int download_id) const = 0;
    virtual ParsedScope parse_page(const std::string& scope, const std::string& html) const = 0;
    virtual std::map<std::string, int> parse_counters(const std::string& /*html*/) const { return {}; }
    virtual bool looks_like_login(const std::string& html) const;
    virtual bool looks_like_challenge(const std::string& html) const;
};

class NexusPhpAdapter : public HrAdapter {
public:
    explicit NexusPhpAdapter(HrAdapterConfig config);
    std::string adapter_name() const override { return "nexusphp"; }
    std::string page_url(const std::string& scope, int page = 1) const override;
    std::string download_url(int download_id) const override;
    ParsedScope parse_page(const std::string& scope, const std::string& html) const override;
    bool looks_like_login(const std::string& html) const override;

protected:
    HrAdapterConfig config_;
    std::string header_key_ = "HR编号";
    std::string scope_param_ = "hrtype";
    std::map<std::string, std::string> scope_map_;
    std::map<std::string, std::string> columns_;
    std::string login_anchor_ = "HR编号";
    std::string scope_value(const std::string& scope) const;
    std::string root() const;
};

class BtschoolAdapter : public NexusPhpAdapter {
public:
    explicit BtschoolAdapter(HrAdapterConfig config);
    std::string adapter_name() const override { return "btschool"; }
    std::map<std::string, int> parse_counters(const std::string& html) const override;
};

class CarptAdapter : public NexusPhpAdapter {
public:
    explicit CarptAdapter(HrAdapterConfig config);
    std::string adapter_name() const override { return "carpt"; }
    std::map<std::string, int> parse_counters(const std::string& html) const override;
    bool looks_like_login(const std::string& html) const override;
};

std::vector<std::string> available_adapters();
std::shared_ptr<HrAdapter> build_adapter(const std::string& name, const HrAdapterConfig& config);
std::optional<std::vector<int>> header_hr_numbers(const std::string& html);
std::map<std::string, int> parse_header_counters(const std::string& html, std::size_t arity,
                                                 const std::vector<std::string>& lanes);

}  // namespace auto_qb::hr