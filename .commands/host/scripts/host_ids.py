"""宿主转发守护进程 S1: token 与作业 id 的构造 / 宽松归一 / 校验(纯标准库, 跨平台)。

token: `dh-` + 12 位 Crockford Base32 随机体(去 I/L/O/U) + 2 位 mod-97 校验字符,
       展示形如 `dh-k7m2-x9q3-f4a8-8c`。校验顺序固定: 格式 -> 校验位 -> 登记表。
       校验位算法: 12 位随机体按 base32 取大端整数, 对 97 取余, 余数再编码为 2 位 base32。
作业 id: 8 位 Crockford Base32 = 7 位随机 + 1 位 Damm 校验位, 展示形如 `k7m2-x9qd`。
       校验表是 32 阶弱全反对称拟群(8 阶 x 4 阶直积), 单字符错与相邻换位必被检出。
       解析严格限当前会话精确命中; 未命中只列编辑距离 <= 2 或唯一前缀的候选(最多 3 条),
       绝不自动采用近似命中。
宽松归一: 大小写不敏感, 去掉连字符与空白, 易混字符 I/L -> 1、O -> 0(U 不在字符集内, 不映射)。
"""
from __future__ import annotations

import re
import secrets

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_VALUE = {ch: i for i, ch in enumerate(ALPHABET)}
_CONFUSABLE = {"I": "1", "L": "1", "O": "0"}
_SEP_RE = re.compile(r"[\s\-]+")

TOKEN_PREFIX = "dh"
TOKEN_BODY_LEN = 12
TOKEN_CHECK_LEN = 2
TOKEN_TOTAL = TOKEN_BODY_LEN + TOKEN_CHECK_LEN
JOB_BODY_LEN = 7
JOB_TOTAL = JOB_BODY_LEN + 1
MAX_CANDIDATES = 3
CANDIDATE_MAX_DISTANCE = 2


class IdentifierError(ValueError):
    """标识校验失败。code in {format, checksum, unregistered}; str(exc) 可直接给用户。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _compact(raw: str) -> str:
    """宽松归一: 去空白/连字符 + 转大写 + 易混字符还原。不校验字符集。"""
    if not isinstance(raw, str):
        raise IdentifierError("format", f"格式非法: 需要字符串, 收到 {type(raw).__name__}")
    text = _SEP_RE.sub("", raw).upper()
    return "".join(_CONFUSABLE.get(ch, ch) for ch in text)


def _require_alphabet(text: str, what: str) -> None:
    for ch in text:
        if ch not in _VALUE:
            raise IdentifierError("format", f"{what} 格式非法: 字符 {ch!r} 不在 Crockford Base32 字符集(去 I/L/O/U)内")


# ------------------------------------------------------------------ token


def _base32_value(symbols: str) -> int:
    value = 0
    for ch in symbols:
        value = value * 32 + _VALUE[ch]
    return value


def token_check_digits(body: str) -> str:
    """12 位随机体 -> 2 位 mod-97 校验字符(val % 97 的两位 base32 表示)。"""
    if not isinstance(body, str) or len(body) != TOKEN_BODY_LEN or any(ch not in _VALUE for ch in body):
        raise ValueError(f"token 随机体必须是 {TOKEN_BODY_LEN} 位 Crockford Base32 字符")
    rem = _base32_value(body) % 97
    return ALPHABET[rem // 32] + ALPHABET[rem % 32]


def _display_token(compact: str) -> str:
    groups = "-".join(compact[i:i + 4] for i in range(0, TOKEN_BODY_LEN, 4))
    return f"{TOKEN_PREFIX}-{groups}-{compact[TOKEN_BODY_LEN:]}"


def new_token() -> str:
    """随机生成一个展示形态 token(带校验位, 尚未登记)。"""
    body = "".join(secrets.choice(ALPHABET) for _ in range(TOKEN_BODY_LEN))
    return _display_token(body + token_check_digits(body))


def token_key(raw: str) -> str:
    """token 的紧凑存储键(14 位大写, 无前缀/连字符); 只做格式归一, 不验校验位。"""
    return normalize_token(raw)


def normalize_token(raw: str) -> str:
    """格式校验 + 归一; 返回 14 位紧凑形态。校验顺序第一关: 只报 format。"""
    text = _compact(raw)
    if len(text) == TOKEN_TOTAL + len(TOKEN_PREFIX) and text.startswith(TOKEN_PREFIX.upper()):
        text = text[len(TOKEN_PREFIX):]
    if len(text) != TOKEN_TOTAL:
        raise IdentifierError(
            "format",
            f"token 格式非法: 应为 {TOKEN_PREFIX}- + {TOKEN_BODY_LEN} 位随机体 + {TOKEN_CHECK_LEN} 位校验, "
            f"实际归一后 {len(text)} 个字符",
        )
    _require_alphabet(text, "token")
    return text


def validate_token(raw: str, is_registered=None) -> str:
    """按 格式 -> 校验位 -> 登记表 顺序校验, 返回展示形态 token。

    is_registered 可为可调用对象(接收展示形态 token)或容器。
    """
    compact = normalize_token(raw)  # 格式
    body, check = compact[:TOKEN_BODY_LEN], compact[TOKEN_BODY_LEN:]
    if token_check_digits(body) != check:
        raise IdentifierError("checksum", "token 校验位不符, 可能抄错")
    display = _display_token(compact)
    if is_registered is not None:
        ok = is_registered(display) if callable(is_registered) else display in is_registered
        if not ok:
            raise IdentifierError("unregistered", f"token 未登记: {display}")
    return display


# ------------------------------------------------------------------ 作业 id

# 32 阶弱全反对称拟群(行 = 左状态, 列 = 右操作数); 由 GF(8) 上 L8(a,b)=2*a xor b 与 4 阶表直积得到。
_DAMM_ROWS = (
    "0123456789ABCDEFGHJKMNPQRSTVWXYZ",
    "23016745AB89EFCDJKGHPQMNTVRSYZWX",
    "32107654BA98FEDCKJHGQPNMVTSRZYXW",
    "1032547698BADCFEHGKJNMQPSRVTXWZY",
    "89ABCDEF01234567RSTVWXYZGHJKMNPQ",
    "AB89EFCD23016745TVRSYZWXJKGHPQMN",
    "BA98FEDC32107654VTSRZYXWKJHGQPNM",
    "98BADCFE10325476SRVTXWZYHGKJNMQP",
    "GHJKMNPQRSTVWXYZ0123456789ABCDEF",
    "JKGHPQMNTVRSYZWX23016745AB89EFCD",
    "KJHGQPNMVTSRZYXW32107654BA98FEDC",
    "HGKJNMQPSRVTXWZY1032547698BADCFE",
    "RSTVWXYZGHJKMNPQ89ABCDEF01234567",
    "TVRSYZWXJKGHPQMNAB89EFCD23016745",
    "VTSRZYXWKJHGQPNMBA98FEDC32107654",
    "SRVTXWZYHGKJNMQP98BADCFE10325476",
    "CDEF89AB45670123WXYZRSTVMNPQGHJK",
    "EFCDAB8967452301YZWXTVRSPQMNJKGH",
    "FEDCBA9876543210ZYXWVTSRQPNMKJHG",
    "DCFE98BA54761032XWZYSRVTNMQPHGKJ",
    "45670123CDEF89ABMNPQGHJKWXYZRSTV",
    "67452301EFCDAB89PQMNJKGHYZWXTVRS",
    "76543210FEDCBA98QPNMKJHGZYXWVTSR",
    "54761032DCFE98BANMQPHGKJXWZYSRVT",
    "WXYZRSTVMNPQGHJKCDEF89AB45670123",
    "YZWXTVRSPQMNJKGHEFCDAB8967452301",
    "ZYXWVTSRQPNMKJHGFEDCBA9876543210",
    "XWZYSRVTNMQPHGKJDCFE98BA54761032",
    "MNPQGHJKWXYZRSTV45670123CDEF89AB",
    "PQMNJKGHYZWXTVRS67452301EFCDAB89",
    "QPNMKJHGZYXWVTSR76543210FEDCBA98",
    "NMQPHGKJXWZYSRVT54761032DCFE98BA",
)
_DAMM = tuple(tuple(_VALUE[ch] for ch in row) for row in _DAMM_ROWS)


def _damm_state(symbols: str) -> int:
    state = 0
    for ch in symbols:
        state = _DAMM[state][_VALUE[ch]]
    return state


def job_check_char(body: str) -> str:
    """7 位随机体 -> 1 位 Damm 校验字符(使整串 8 位跑完状态归零)。"""
    if not isinstance(body, str) or len(body) != JOB_BODY_LEN or any(ch not in _VALUE for ch in body):
        raise ValueError(f"作业 id 随机体必须是 {JOB_BODY_LEN} 位 Crockford Base32 字符")
    row = _DAMM[_damm_state(body)]
    return ALPHABET[row.index(0)]


def format_job_id(compact: str) -> str:
    """8 位紧凑串 -> 展示形态 xxxx-xxxx(只做格式归一, 不验校验位)。"""
    key = normalize_job_id(compact)
    return f"{key[:4]}-{key[4:]}"


def new_job_id() -> str:
    """随机生成一个完整的展示形态作业 id(7 随机 + 1 Damm 校验)。"""
    body = "".join(secrets.choice(ALPHABET) for _ in range(JOB_BODY_LEN))
    return format_job_id(body + job_check_char(body))


def normalize_job_id(raw: str) -> str:
    """格式校验 + 归一; 返回 8 位紧凑形态。"""
    text = _compact(raw)
    if len(text) != JOB_TOTAL:
        raise IdentifierError("format", f"作业 id 格式非法: 应为 {JOB_TOTAL} 位 Crockford Base32(展示 xxxx-xxxx), 实际 {len(text)} 个字符")
    _require_alphabet(text, "作业 id")
    return text


def validate_job_id(raw: str) -> str:
    """格式 + Damm 校验位验证; 返回展示形态。"""
    key = normalize_job_id(raw)
    if _damm_state(key) != 0:
        raise IdentifierError("checksum", "作业 id 校验位不符, 可能抄错")
    return f"{key[:4]}-{key[4:]}"


def job_key(raw: str) -> str:
    """作业 id 的紧凑存储键(8 位大写, 无连字符); 只做格式归一, 不验校验位。"""
    return normalize_job_id(raw)


def _levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def resolve_job_id(raw: str, known_ids, limit: int = MAX_CANDIDATES) -> tuple[str | None, list[str]]:
    """在当前会话的已知作业 id 中解析 raw。

    精确命中(归一后紧凑串相等)才返回 (展示形态, []); 未命中返回 (None, 候选列表),
    候选来自编辑距离 <= 2 或唯一前缀, 按距离与 id 排序, 最多 limit 条(硬上限 3)。绝不自动采用。
    """
    try:
        probe = _compact(raw)
    except IdentifierError:
        return None, []
    known = []
    for item in known_ids:
        try:
            known.append(normalize_job_id(item))
        except IdentifierError:
            continue
    known = sorted(set(known))
    if probe in known:
        return f"{probe[:4]}-{probe[4:]}", []
    scored: dict[str, tuple[int, str]] = {}
    prefix_hits = [k for k in known if probe and k.startswith(probe)]
    for k in known:
        dist = _levenshtein(probe, k)
        if dist <= CANDIDATE_MAX_DISTANCE or (len(prefix_hits) == 1 and k == prefix_hits[0]):
            scored[k] = (dist, k)
    cap = max(0, min(int(limit), MAX_CANDIDATES))
    ordered = sorted(scored.values())[:cap]
    return None, [f"{k[:4]}-{k[4:]}" for _, k in ordered]