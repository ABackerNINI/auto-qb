"""WebUI 响应边界 URL 凭据脱敏(对齐 C++ state_redaction.hpp / url_credential_redaction.hpp)。

issue 26-12-30-1606 (parity B5): Python 侧 /api/state 与 /api/search 的行载荷曾保留
comment / created_by 明文, tracker 入库哈希的 query 值也与 C++ 的 ``***`` 掩码口径不一致。
本模块在**响应装配边界**对载荷做只读副本脱敏, 绝不改动内部缓存视图 / 增量时间线:
  - 内部 flat_view / group_view / singles_view / shows_view 与 _row_index 仍吃原始
    (入库已脱敏 tracker 的)行对象, 字段级差分、搜索匹配、站点绑定、规则表达式语义不变;
  - 数组字符串元素按 C++ 两端语义分流: /api/state 原样透传(tags / removed),
    /api/search 继承父键脱敏(module.cpp::mask_search_credentials)。

规则与 C++ 两处单点一一对应:
  - /api/state: state_redaction.hpp::mask_member —— 敏感键非空且非 "********" 一律
    "********"; 其余 URL 值掩主 authority userinfo + query/fragment 凭据, 保留 benign
    fragment; tracker-like 字段与 magnet URL 掩全部 query 值。
  - /api/search: url_credential_redaction.hpp::mask_search_url —— 丢弃 fragment, 掩
    userinfo, query 凭据按 key/tracker-like 规则掩为 "***"。
"""

from __future__ import annotations

from typing import Any, Callable

MASK = "***"
MASK_SENTINEL = "********"
MAX_NESTING_DEPTH = 32

# C++ state_redaction.hpp::key_is_sensitive
_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "passkey",
    "token",
    "secret",
    "cookie",
    "authkey",
    "api_key",
    "apikey",
    "authorization",
    "session",
    "pwd",
    "credential",
    "access_key",
    "secret_key",
    "signature",
)
# 泛化凭据片段要求 ASCII 词边界, 避免误掩 authority / author / passport 等良性键
_BOUNDARY_SENSITIVE_KEY_PARTS = ("auth", "pass")
# C++ url_credential_redaction.hpp::query_key_is_credential
_CREDENTIAL_QUERY_PARTS = (
    "passkey",
    "authkey",
    "authorization",
    "auth",
    "token",
    "secret",
    "password",
    "passwd",
    "pass",
    "pwd",
    "apikey",
    "api_key",
    "access_key",
    "secret_key",
    "credential",
    "session",
    "cookie",
    "signature",
    "sig",
    "uid",
    "sid",
    "key",
)
_TRACKER_LIKE_PARTS = ("tracker", "announce", "magnet")
_ENCODED_SECRET_MARKERS = ("%3f", "%3a%2f%2f", "%3d", "%26", "%40")

# C++ 的 lower_ascii 只折 ASCII A-Z; 用 translate 避免 Unicode 小写映射引入差异
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_HEX_DIGITS = "0123456789abcdef"


def _ascii_lower(value: str) -> str:
    return value.translate(_ASCII_LOWER)


def _contains_ci(haystack: str, needle: str) -> bool:
    return needle in _ascii_lower(haystack)


def _find_first_of(value: str, chars: str, start: int) -> int:
    """等价于 C++ std::string_view::find_first_of(chars, start)。"""
    end = len(value)
    for i in range(start, end):
        if value[i] in chars:
            return i
    return -1


def _authority_limit(value: str, authority: int) -> int:
    """主 authority 段结束位置。

    无字面 '@' 或首个 '@' 在首个 '?' 之前时, authority 止于首个 '/?#' —— host
    之后的 '?' 即 query 起点, query 内的 '/' 或 '@' 不算 authority 的一部分(F1/F2/F5)。
    '?' 在首个 '@' 之前则属于 userinfo(F26 q_in_userinfo): 从首个 '@' 之后继续找
    首个 '/?#' 作为终点, 既容纳未编码密码内嵌 '@', 又不让 query 内的 '@' 充当 host 分隔符(F9)。
    """
    base_end = _find_first_of(value, "/#", authority)
    limit = len(value) if base_end == -1 else base_end
    at = value.find("@", authority, limit)
    question = value.find("?", authority, limit)
    if at == -1 or question == -1 or at < question:
        return question if question != -1 else limit
    after_at = _find_first_of(value, "/?#", at + 1)
    return len(value) if after_at == -1 else after_at


def _find_last_at_in_authority(value: str, authority: int, limit: int) -> int:
    """authority 段 [authority, limit) 内末个 '@'(RFC 3986 host 分隔符)。

    未编码密码内嵌字面 '@' 时首个 '@' 不是 host 边界; 取末个 '@' 避免凭据残留
    (issue 26-12-31-0446 F2, 与 C++ url_credential_redaction.hpp 同口径)。
    """
    if limit <= authority:
        return -1
    return value.rfind("@", authority, limit)


def _encoded_userinfo_host_start(value: str, authority: int, end: int) -> int:
    """%40 编码 userinfo 之后的 host 起点(末个 %40 之后)。

    与 infra.utils._split_url 的 rsplit('%40', 1) 对齐; 编码 userinfo 统一掩为
    '***@host' 而非整段 '***', 与 mask_tracker_url 入库口径及站点绑定一致
    (issue 26-12-31-0446 F11)。
    """
    if end <= authority:
        return -1
    pos = _ascii_lower(value[authority:end]).rfind("%40")
    return -1 if pos == -1 else authority + pos + 3


def _split_segments(text: str) -> list[str]:
    """按 '&;' 切段并保留分隔符(与 C++ mask_query 的段序/分隔语义一致)。"""
    segments: list[str] = []
    start = 0
    while True:
        sep = _find_first_of(text, "&;", start)
        end = len(text) if sep == -1 else sep
        segments.append(text[start:end])
        if sep == -1:
            break
        segments.append(text[sep])
        start = sep + 1
    return segments


def _contains_boundary_ci(haystack: str, needle: str) -> bool:
    """ASCII 字母数字词边界内的大小写不敏感子串命中(与 C++ 同口径)。"""
    start = 0
    while True:
        i = haystack.find(needle, start)
        if i == -1:
            return False
        before = i == 0 or not (haystack[i - 1].isascii() and haystack[i - 1].isalnum())
        end = i + len(needle)
        after = end == len(haystack) or not (haystack[end].isascii() and haystack[end].isalnum())
        if before and after:
            return True
        start = i + 1


def key_is_sensitive(key: str) -> bool:
    low = _ascii_lower(key)
    if any(part in low for part in _SENSITIVE_KEY_PARTS):
        return True
    return any(_contains_boundary_ci(low, part) for part in _BOUNDARY_SENSITIVE_KEY_PARTS)


def query_key_is_credential(key: str) -> bool:
    low = _ascii_lower(key)
    return any(part in low for part in _CREDENTIAL_QUERY_PARTS)


def tracker_like_key(key: str) -> bool:
    low = _ascii_lower(key)
    return any(part in low for part in _TRACKER_LIKE_PARTS)


def is_magnet_url(value: str) -> bool:
    return len(value) >= 7 and _ascii_lower(value[:7]) == "magnet:"


def url_is_tracker_like(value: str) -> bool:
    return is_magnet_url(value) or _contains_ci(value, "/announce") or _contains_ci(value, "tracker")


def looks_like_url(value: str) -> bool:
    return "://" in value or is_magnet_url(value)


def bare_url_hides_encoded_userinfo(segment: str) -> bool:
    scheme = segment.find("://")
    if scheme == -1:
        return False
    authority = scheme + 3
    end = _find_first_of(segment, "/?#", authority)
    host = segment[authority:] if end == -1 else segment[authority:end]
    return "%40" in _ascii_lower(host)


def value_needs_url_redaction(value: str) -> bool:
    return "@" in value or "?" in value or "#" in value or _contains_ci(value, "%40")


def percent_decode(value: str) -> str:
    """%XX 逐字节解码, 非法转义原样保留(与 C++ percent_decode 一致)。"""
    out: list[str] = []
    i = 0
    n = len(value)
    while i < n:
        if value[i] == "%" and i + 2 < n:
            hi = _HEX_DIGITS.find(_ascii_lower(value[i + 1]))
            lo = _HEX_DIGITS.find(_ascii_lower(value[i + 2]))
            if hi >= 0 and lo >= 0:
                out.append(chr(hi * 16 + lo))
                i += 3
                continue
        out.append(value[i])
        i += 1
    return "".join(out)


def query_value_hides_encoded_secret(value: str) -> bool:
    low = _ascii_lower(value)
    if any(marker in low for marker in ("%3f", "%3a%2f%2f")) or bare_url_hides_encoded_userinfo(value):
        return True
    if "%3d" in low or "%26" in low:
        return query_needs_masking(percent_decode(value), False)
    return False


def query_value_hides_url(value: str) -> bool:
    return query_value_hides_encoded_secret(value) or (looks_like_url(value) and ("@" in value or "?" in value))


def segment_is_bare_url(segment: str) -> bool:
    return looks_like_url(segment) and ("@" in segment or "?" in segment)


def bare_segment_needs_masking(segment: str) -> bool:
    low = _ascii_lower(segment)
    return any(marker in low for marker in _ENCODED_SECRET_MARKERS)


def query_needs_masking(query: str, tracker_field: bool) -> bool:
    if not query:
        return False
    if tracker_field:
        return True
    for seg in _split_segments(query):
        if seg in ("&", ";"):
            continue
        if segment_is_bare_url(seg):
            return True
        key, eq, value = seg.partition("=")
        if eq:
            if query_key_is_credential(key) or query_value_hides_url(value):
                return True
        elif bare_segment_needs_masking(seg):
            return True
    return False


def mask_query(query: str, tracker_field: bool, depth: int = MAX_NESTING_DEPTH) -> str:
    out: list[str] = []
    for seg in _split_segments(query):
        if seg in ("&", ";"):
            out.append(seg)
            continue
        key, eq, value = seg.partition("=")
        if not eq:
            if bare_segment_needs_masking(seg):
                out.append(MASK)
            elif segment_is_bare_url(seg):
                out.append(mask_search_url(seg, url_is_tracker_like(seg), depth - 1) if depth > 0 else MASK)
            else:
                out.append(seg)
        else:
            mask_value = tracker_field or query_key_is_credential(key)
            out.append(key)
            out.append("=")
            if mask_value or query_value_hides_encoded_secret(value):
                out.append(MASK)
            elif looks_like_url(value):
                out.append(mask_search_url(value, url_is_tracker_like(value), depth - 1) if depth > 0 else MASK)
            else:
                out.append(value)
    return "".join(out)


def mask_search_url(raw: str, tracker_field: bool, depth: int = MAX_NESTING_DEPTH) -> str:
    """C++ url_credential_redaction.hpp::mask_search_url: 丢 fragment + 掩 userinfo/query。"""
    mask_all = tracker_field or url_is_tracker_like(raw)
    if not raw or not looks_like_url(raw):
        return raw
    value = raw.split("#", 1)[0]
    scheme_end = value.find("://")
    if scheme_end != -1:
        authority = _authority_limit(value, scheme_end + 3)
        at = _find_last_at_in_authority(value, scheme_end + 3, authority)
        if at != -1:
            value = value[:scheme_end + 3] + MASK + value[at:]
        elif at == -1 and bare_url_hides_encoded_userinfo(value):
            encoded_end = _find_first_of(value, "/?#", scheme_end + 3)
            end = len(value) if encoded_end == -1 else encoded_end
            host_start = _encoded_userinfo_host_start(value, scheme_end + 3, end)
            value = value[:scheme_end + 3] + MASK + "@" + value[host_start:]
    query_start = value.find("?")
    if query_start == -1:
        return value
    return value[:query_start + 1] + mask_query(value[query_start + 1:], mask_all, depth)


def mask_fragment(fragment_text: str, mask_all: bool, depth: int = MAX_NESTING_DEPTH) -> str:
    """C++ url_credential_redaction.hpp::mask_fragment: 保留 benign fragment。"""
    if not fragment_text:
        return ""
    pre: list[str] = []
    for seg in _split_segments(fragment_text):
        if seg in ("&", ";"):
            pre.append(seg)
            continue
        if bare_url_hides_encoded_userinfo(seg):
            pre.append(MASK)
        elif segment_is_bare_url(seg):
            pre.append(mask_search_url(seg, mask_all or url_is_tracker_like(seg), depth - 1) if depth > 0 else MASK)
        else:
            pre.append(seg)
    return mask_query("".join(pre), mask_all, depth)


def search_url_needs_masking(raw: str, tracker_field: bool) -> bool:
    mask_all = tracker_field or url_is_tracker_like(raw)
    if not raw or not looks_like_url(raw):
        return False
    scheme_end = raw.find("://")
    if scheme_end != -1:
        authority = _authority_limit(raw, scheme_end + 3)
        if _find_last_at_in_authority(raw, scheme_end + 3, authority) != -1:
            return True
        if bare_url_hides_encoded_userinfo(raw):
            return True
    query_start = raw.find("?")
    if query_start == -1:
        return False
    query_end = raw.find("#", query_start)
    query = raw[query_start + 1:] if query_end == -1 else raw[query_start + 1:query_end]
    return query_needs_masking(query, mask_all)


def mask_state_url(value: str, tracker_field: bool) -> str | None:
    """C++ state_redaction.hpp::mask_state_url: 有脱敏时返回新串, 否则 None。"""
    scheme = value.find("://")
    magnet_url = is_magnet_url(value)
    authority = 0 if scheme == -1 else scheme + 3
    fragment = value.find("#", authority)
    fragment_end = len(value) if fragment == -1 else fragment
    authority_mark = _find_first_of(value, "/?#", authority) if scheme != -1 else -1

    at = -1
    encoded_end = -1
    mask_userinfo = False
    encoded_userinfo = False
    if scheme != -1 and not magnet_url:
        primary_limit = _authority_limit(value, authority)
        at = _find_last_at_in_authority(value, authority, primary_limit)
        if at != -1 and authority < at < primary_limit and value[authority:at] != MASK:
            mask_userinfo = True
        elif at == -1 and bare_url_hides_encoded_userinfo(value):
            mask_userinfo = True
            encoded_userinfo = True
            encoded_end = _find_first_of(value, "/?#", authority)
            end = len(value) if encoded_end == -1 else encoded_end
            at = _encoded_userinfo_host_start(value, authority, end)

    query_start = -1
    query_from = -1
    if magnet_url:
        query_from = 7
    elif scheme != -1:
        if encoded_userinfo:
            query_from = encoded_end
        elif mask_userinfo:
            query_from = at + 1
        elif authority_mark != -1 and authority_mark < fragment_end:
            query_from = authority_mark
        else:
            query_from = authority
    if query_from != -1 and query_from < fragment_end:
        # Python str.find 返回绝对下标, 不再叠加 query_from
        abs_q = value.find("?", query_from, fragment_end)
        if abs_q != -1:
            query_start = abs_q
    if not encoded_userinfo and mask_userinfo and query_start != -1 and at >= query_start:
        mask_userinfo = False

    query_end = fragment_end
    query = "" if query_start == -1 else value[query_start + 1:query_end]
    fragment_text = "" if fragment == -1 else value[fragment + 1:]
    mask_all = tracker_field or url_is_tracker_like(value)

    masked_query = ""
    mask_query_flag = False
    if query_needs_masking(query, mask_all):
        masked_query = mask_query(query, mask_all)
        mask_query_flag = masked_query != query

    masked_fragment = ""
    mask_fragment_flag = False
    if query_needs_masking(fragment_text, mask_all):
        masked_fragment = mask_fragment(fragment_text, mask_all)
        mask_fragment_flag = masked_fragment != fragment_text

    if not (mask_userinfo or mask_query_flag or mask_fragment_flag):
        return None

    head_end = query_start if query_start != -1 else (fragment if fragment != -1 else len(value))
    out: list[str] = []
    if mask_userinfo:
        out.append(value[:authority])
        out.append(MASK + "@" if encoded_userinfo else MASK)
        if head_end > at:
            out.append(value[at:head_end])
    else:
        out.append(value[:head_end])
    if query_start != -1:
        out.append("?")
        out.append(masked_query if mask_query_flag else value[query_start + 1:query_end])
    if fragment != -1:
        out.append("#")
        out.append(masked_fragment if mask_fragment_flag else fragment_text)
    return "".join(out)


def mask_state_member(key: str, value: str) -> str:
    """C++ state_redaction.hpp::mask_member。"""
    if key_is_sensitive(key):
        return value if not value or value == MASK_SENTINEL else MASK_SENTINEL
    if value_needs_url_redaction(value) and looks_like_url(value):
        return mask_state_url(value, tracker_like_key(key)) or value
    return value


def mask_search_member(key: str, value: str) -> str:
    """C++ module.cpp::mask_search_credentials 的字符串成员规则。"""
    tracker_field = tracker_like_key(key)
    if search_url_needs_masking(value, tracker_field):
        return mask_search_url(value, tracker_field)
    return value


def _redact_payload(
    node: Any, member_fn: Callable[[str, str], str], *, key: str = "", mask_array_strings: bool = False
) -> Any:
    """写时复制遍历: 只改对象字符串成员; 数组字符串按 C++ 两端语义分流。

    - /api/state (C++ redact_node): 数组字符串元素原样透传(tags/removed 等);
    - /api/search (C++ mask_search_credentials): 数组递归继承父键, 数组字符串
      按父键规则脱敏。
    """
    if isinstance(node, dict):
        out = None
        for child_key, value in node.items():
            if isinstance(value, str):
                masked = member_fn(child_key, value)
                if masked != value:
                    if out is None:
                        out = dict(node)
                    out[child_key] = masked
            else:
                child = _redact_payload(value, member_fn, key=child_key, mask_array_strings=mask_array_strings)
                if child is not value:
                    if out is None:
                        out = dict(node)
                    out[child_key] = child
        return node if out is None else out
    if isinstance(node, list):
        out = None
        for i, value in enumerate(node):
            if isinstance(value, str):
                if not mask_array_strings:
                    continue
                masked = member_fn(key, value)
                if masked != value:
                    if out is None:
                        out = list(node)
                    out[i] = masked
                continue
            child = _redact_payload(value, member_fn, key=key, mask_array_strings=mask_array_strings)
            if child is not value:
                if out is None:
                    out = list(node)
                out[i] = child
        return node if out is None else out
    return node


def redact_state_payload(payload: Any) -> Any:
    """/api/state 响应载荷脱敏(不修改入参, 无敏感值时原样返回)。"""
    return _redact_payload(payload, mask_state_member)


def redact_search_payload(payload: Any) -> Any:
    """/api/search 响应载荷脱敏(不修改入参, 无敏感值时原样返回)。"""
    return _redact_payload(payload, mask_search_member, mask_array_strings=True)
