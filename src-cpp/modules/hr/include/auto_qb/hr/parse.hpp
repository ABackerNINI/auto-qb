#pragma once

#include <cstddef>
#include <optional>
#include <string>
#include <vector>

namespace auto_qb::hr {

std::optional<long long> parse_size(const std::string& text);
std::optional<long long> parse_duration(const std::string& text);
std::optional<double> parse_ratio(const std::string& text);
// 输出 "YYYY-MM-DD HH:MM:SS"；失败 nullopt。
std::optional<std::string> parse_datetime(const std::string& text);

struct Row;
struct Cell {
    std::string text;
    std::vector<std::string> hrefs;
    std::vector<Row> rows;
};
struct Row {
    std::vector<Cell> cells;
};

struct Table {
    std::vector<std::string> columns;
    std::vector<Row> rows;
};

std::string cell_text(const Cell& cell);
std::vector<Row> flat_rows(const std::vector<Row>& rows);
Table extract_table(const std::string& html, const std::string& header_key, std::size_t header_column = 0);
int column_index(const std::vector<std::string>& columns, const std::string& key);
bool has_next_page(const std::string& html, const std::string& page_file = "myhr.php");
std::optional<std::pair<int, int>> page_bounds(const std::string& html);
std::optional<std::pair<int, int>> page_javascript_marks(const std::string& html);

struct OrderViolation {
    std::string direction;
    int inversions = 0;
    int first_at = -1;
    int comparable = 0;
    int total = 0;
    bool ok = false;
    bool insufficient = false;
};

OrderViolation order_violations(const std::vector<std::optional<double>>& values);
bool cross_page_violation(const std::vector<std::optional<double>>& prev,
                          const std::vector<std::optional<double>>& cur, const std::string& direction);

}  // namespace auto_qb::hr