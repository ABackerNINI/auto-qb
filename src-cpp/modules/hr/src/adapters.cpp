#include "auto_qb/hr/adapters.hpp"
#include "auto_qb/hr/parse.hpp"

#include <algorithm>
#include <cctype>
#include <regex>

namespace auto_qb::hr {
namespace {

const std::map<std::string, std::string> kStandardColumns = {
    {"tid", "HR编号"}, {"name", "种子名称"}, {"uploaded", "上传量"}, {"downloaded", "下载量"},
    {"ratio", "分享率"}, {"need_seed", "还需做种时间"}, {"done", "完成时间"}, {"remain", "剩余达标时间"}};

std::string strip_tags(const std::string& s) {
    std::string out;
    bool in_tag = false;
    for (char c : s) {
        if (c == '<') in_tag = true;
        else if (c == '>') in_tag = false;
        else if (!in_tag) out.push_back(c);
    }
    return out;
}

std::optional<int> dl_id_of(const std::vector<Cell>& cells) {
    static const std::regex pats[] = {std::regex(R"(download\.php\?id=(\d+))"),
                                      std::regex(R"(details\.php\?id=(\d+))")};
    for (const auto& pat : pats) {
        for (const auto& cell : cells) {
            for (const auto& href : cell.hrefs) {
                std::smatch m;
                if (std::regex_search(href, m, pat)) {
                    try { return std::stoi(m[1].str()); } catch (...) {}
                }
            }
        }
    }
    return std::nullopt;
}

bool is_blank(const std::vector<Cell>& cells, int index) {
    return index < 0 || static_cast<std::size_t>(index) >= cells.size() || cell_text(cells[static_cast<std::size_t>(index)]).empty();
}

std::string cell_at(const std::vector<Cell>& cells, int index) {
    if (index < 0 || static_cast<std::size_t>(index) >= cells.size()) return "";
    return cell_text(cells[static_cast<std::size_t>(index)]);
}

}  // namespace

bool HrAdapter::looks_like_login(const std::string& html) const {
    bool marker = html.find("takelogin.php") != std::string::npos || html.find("name=\"password\"") != std::string::npos;
    return marker && html.find("HR编号") == std::string::npos;
}

bool HrAdapter::looks_like_challenge(const std::string& html) const {
    std::string lower = html;
    std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    for (const char* marker : {"just a moment", "cf-chl", "__cf_chl", "attention required", "checking your browser"}) {
        if (lower.find(marker) != std::string::npos) return true;
    }
    return false;
}

NexusPhpAdapter::NexusPhpAdapter(HrAdapterConfig config)
    : config_(std::move(config)), columns_(kStandardColumns) {
    scope_map_ = {{"A", "A"}, {"B", "B"}, {"C", "C"}, {"D", "D"}};
    if (config_.page_param.empty()) config_.page_param = "page";
}

std::string NexusPhpAdapter::scope_value(const std::string& scope) const {
    auto it = scope_map_.find(scope);
    return it == scope_map_.end() ? scope : it->second;
}

std::string NexusPhpAdapter::root() const {
    const auto& u = config_.hr_page_url;
    auto scheme_pos = u.find("://");
    if (scheme_pos == std::string::npos) return "";
    std::size_t start = scheme_pos + 3;
    std::size_t end = u.find_first_of("/?#", start);
    if (end == std::string::npos) end = u.size();
    return u.substr(0, end);
}

std::string NexusPhpAdapter::page_url(const std::string& scope, int page) const {
    std::string url = config_.hr_page_url + "?" + scope_param_ + "=" + scope_value(scope);
    if (page > 1) url += "&" + config_.page_param + "=" + std::to_string(page);
    return url;
}

std::string NexusPhpAdapter::download_url(int download_id) const {
    std::string path = config_.download_path;
    std::size_t p = 0;
    while ((p = path.find("{id}", p)) != std::string::npos) {
        path.replace(p, 4, std::to_string(download_id));
        p += 1;
    }
    return root() + path;
}

ParsedScope NexusPhpAdapter::parse_page(const std::string& scope, const std::string& html) const {
    ParsedScope parsed;
    parsed.scope = scope;
    Table table = extract_table(html, header_key_);
    if (table.columns.empty()) return parsed;
    std::map<std::string, int> idx;
    for (const auto& [key, name] : columns_) idx[key] = column_index(table.columns, name);
    int i_tid = idx["tid"];
    if (i_tid < 0) return parsed;
    std::vector<std::string> required = {"name", "need_seed", "remain"};
    int missing = 0;
    for (const auto& row : table.rows) {
        if (i_tid < 0 || static_cast<std::size_t>(i_tid) >= row.cells.size()) break;
        std::string tid_text = cell_text(row.cells[static_cast<std::size_t>(i_tid)]);
        if (tid_text.empty() || !std::all_of(tid_text.begin(), tid_text.end(), [](unsigned char c) { return std::isdigit(c); })) break;
        HrEntry e;
        try { e.tid = std::stoi(tid_text); } catch (...) { break; }
        e.dl_id = dl_id_of(row.cells);
        e.name = cell_at(row.cells, idx["name"]);
        e.lane = scope;
        e.uploaded_bytes = parse_size(cell_at(row.cells, idx["uploaded"]));
        e.downloaded_bytes = parse_size(cell_at(row.cells, idx["downloaded"]));
        e.ratio = parse_ratio(cell_at(row.cells, idx["ratio"]));
        e.need_seed_seconds = parse_duration(cell_at(row.cells, idx["need_seed"]));
        e.done_iso = parse_datetime(cell_at(row.cells, idx["done"]));
        e.remain_seconds = parse_duration(cell_at(row.cells, idx["remain"]));
        parsed.entries.push_back(std::move(e));
        for (const auto& key : required) {
            if (is_blank(row.cells, idx[key])) { ++missing; break; }
        }
    }
    parsed.row_count = static_cast<int>(parsed.entries.size());
    parsed.has_next = has_next_page(html);
    parsed.header_found = true;
    parsed.missing_field_rate = parsed.row_count > 0 ? static_cast<double>(missing) / parsed.row_count : 0.0;
    return parsed;
}

bool NexusPhpAdapter::looks_like_login(const std::string& html) const {
    bool marker = html.find("takelogin.php") != std::string::npos || html.find("name=\"password\"") != std::string::npos;
    return marker && html.find(login_anchor_) == std::string::npos;
}

BtschoolAdapter::BtschoolAdapter(HrAdapterConfig config) : NexusPhpAdapter(std::move(config)) {}
std::map<std::string, int> BtschoolAdapter::parse_counters(const std::string& html) const {
    return parse_header_counters(html, 2, {"A", "C"});
}

CarptAdapter::CarptAdapter(HrAdapterConfig config) : NexusPhpAdapter(std::move(config)) {
    header_key_ = "H&R ID";
    login_anchor_ = "H&R ID";
    scope_param_ = "status";
    scope_map_ = {{"A", "1"}, {"B", "2"}, {"C", "3"}, {"D", "4"}};
    columns_ = kStandardColumns;
    columns_["tid"] = "H&R ID";
    columns_["done"] = "下载完成时间";
    columns_["remain"] = "剩余考察时间";
}
std::map<std::string, int> CarptAdapter::parse_counters(const std::string& html) const {
    return parse_header_counters(html, 3, {"A", "C"});
}
bool CarptAdapter::looks_like_login(const std::string& html) const {
    bool marker = html.find("takelogin.php") != std::string::npos || html.find("name=\"password\"") != std::string::npos;
    return marker && html.find("H&R ID") == std::string::npos;
}

std::vector<std::string> available_adapters() {
    return {"btschool", "carpt", "nexusphp"};
}

std::shared_ptr<HrAdapter> build_adapter(const std::string& name, const HrAdapterConfig& config) {
    if (name == "btschool") return std::make_shared<BtschoolAdapter>(config);
    if (name == "carpt") return std::make_shared<CarptAdapter>(config);
    if (name.empty() || name == "nexusphp") return std::make_shared<NexusPhpAdapter>(config);
    return nullptr;
}

std::optional<std::vector<int>> header_hr_numbers(const std::string& html) {
    std::size_t cls = html.find("class=\"color_bonus\"");
    if (cls == std::string::npos) return std::nullopt;
    std::size_t gt = html.find('>', cls);
    if (gt == std::string::npos) return std::nullopt;
    std::size_t font_end = html.find("</font>", gt);
    if (font_end == std::string::npos) return std::nullopt;
    std::string label = html.substr(gt + 1, font_end - (gt + 1));
    std::string compact;
    for (unsigned char c : label) if (!std::isspace(c)) compact.push_back(static_cast<char>(c));
    if (compact.find("H&amp;R") == std::string::npos) return std::nullopt;
    std::size_t a_end = html.find("</a>", font_end);
    if (a_end == std::string::npos) return std::nullopt;
    std::string carrier = html.substr(font_end + 7, a_end - (font_end + 7));
    if (carrier.size() > 260) return std::nullopt;
    std::string text = strip_tags(carrier);
    std::vector<int> nums;
    std::regex num_re(R"(\d+)");
    for (std::sregex_iterator it(text.begin(), text.end(), num_re), end; it != end; ++it) {
        try { nums.push_back(std::stoi(it->str())); } catch (...) {}
    }
    if (nums.empty()) return std::nullopt;
    return nums;
}

std::map<std::string, int> parse_header_counters(const std::string& html, std::size_t arity,
                                                 const std::vector<std::string>& lanes) {
    auto nums = header_hr_numbers(html);
    if (!nums || nums->size() != arity) return {};
    std::map<std::string, int> out;
    for (std::size_t i = 0; i < lanes.size() && i < nums->size(); ++i) out[lanes[i]] = (*nums)[i];
    return out;
}

}  // namespace auto_qb::hr