"""host_ids.py 单测: token(mod-97) 与作业 id(Damm) 的构造 / 归一 / 校验 / 近似候选。

## 测试计划
- test_new_token_shape_and_roundtrip      新 token 符合 dh-4-4-4-2 展示形且无登记校验位通过
- test_token_checksum_detects_tamper      随机体/校验位改一字符 -> checksum 错且文案含「校验位不符, 可能抄错」
- test_token_lenient_normalization        大小写/空白/连字符/I/L->1/O->0 归一后等价
- test_token_validation_order             格式 -> 校验位 -> 登记表, 前关不过不落后关
- test_token_format_errors                长度错/非法字符(含 U)/非字符串 -> format
- test_token_check_digits_rejects_bad     校验字符计算拒绝非法随机体
- test_new_job_id_shape_and_roundtrip     新作业 id 为 xxxx-xxxx 且校验通过
- test_job_check_detects_errors           任意单字符错与相邻换位均被 Damm 检出
- test_job_lenient_normalization          作业 id 大小写/空白/连字符/易混字符归一
- test_job_format_errors                  作业 id 长度错/非法字符/非字符串 -> format
- test_damm_table_is_tas                32 阶表行列均为排列且满足全反对称(TAS)性质
- test_resolve_exact_hit                  精确命中返回展示形态且无候选(归一后仍命中)
- test_resolve_near_candidates            编辑距离 <=2 / 唯一前缀列候选; 距离 3 不列
- test_resolve_ambiguous_prefix           多义前缀不列候选
- test_resolve_candidates_capped          候选最多 3 条(limit>3 硬钳制, limit<=0 为空); 非法已知项忽略
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_ids as ids  # noqa: E402

TOKEN_RE = re.compile(r"^dh-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{2}$")
JOB_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}$")


def _mk_token(body: str) -> str:
    return ids._display_token(body + ids.token_check_digits(body))


def _mk_job(body: str) -> str:
    return ids.format_job_id(body + ids.job_check_char(body))


class TokenTest(unittest.TestCase):
    def test_new_token_shape_and_roundtrip(self):
        for _ in range(20):
            tok = ids.new_token()
            self.assertRegex(tok, TOKEN_RE)
            self.assertEqual(ids.validate_token(tok), tok)
            self.assertEqual(len(ids.token_key(tok)), 14)

    def test_token_checksum_detects_tamper(self):
        for _ in range(10):
            tok = ids.new_token()
            compact = ids.token_key(tok)
            pos = 3
            bad_body = compact[:pos] + ("0" if compact[pos] != "0" else "1") + compact[pos + 1:12]
            bad = ids._display_token(bad_body + compact[12:])
            with self.assertRaises(ids.IdentifierError) as ctx:
                ids.validate_token(bad)
            self.assertEqual(ctx.exception.code, "checksum")
            self.assertIn("校验位不符, 可能抄错", str(ctx.exception))
            bad_check = compact[:13] + ("0" if compact[13] != "0" else "1")
            with self.assertRaises(ids.IdentifierError) as ctx2:
                ids.validate_token(ids._display_token(bad_check))
            self.assertEqual(ctx2.exception.code, "checksum")

    def test_token_lenient_normalization(self):
        tok = _mk_token("0123456789AB")
        self.assertEqual(ids.validate_token(tok), tok)
        noisy = "  " + tok.upper().replace("-", " ").replace("0", "o").replace("1", "l") + " "
        self.assertEqual(ids.validate_token(noisy), tok)
        # 去掉 dh 前缀 / 紧凑大写同样接受
        self.assertEqual(ids.validate_token(ids.token_key(tok).lower()), tok)
        self.assertEqual(ids.token_key(tok), "0123456789AB" + ids.token_check_digits("0123456789AB"))
        # 紧凑串自身以 DH 开头(无前缀)时不能被误当成带前缀
        dh_tok = _mk_token("DH0123456789")
        self.assertTrue(ids.token_key(dh_tok).startswith("DH"))
        self.assertEqual(ids.validate_token(ids.token_key(dh_tok)), dh_tok)

    def test_token_validation_order(self):
        tok = _mk_token("ABCDEFGHJKMN")
        # 格式错优先于校验位与登记表
        with self.assertRaises(ids.IdentifierError) as ctx:
            ids.validate_token("dh-UUUU", is_registered=lambda _: False)
        self.assertEqual(ctx.exception.code, "format")
        self.assertIn("格式", str(ctx.exception))
        # 校验位错优先于登记表
        compact = ids.token_key(tok)
        broken = ids._display_token(compact[:12] + ("00" if compact[12:] != "00" else "11"))
        with self.assertRaises(ids.IdentifierError) as ctx:
            ids.validate_token(broken, is_registered=lambda _: False)
        self.assertEqual(ctx.exception.code, "checksum")
        # 校验位通过但未登记
        with self.assertRaises(ids.IdentifierError) as ctx:
            ids.validate_token(tok, is_registered=set())
        self.assertEqual(ctx.exception.code, "unregistered")
        self.assertIn("未登记", str(ctx.exception))
        # 已登记(容器 / 回调)放行
        self.assertEqual(ids.validate_token(tok, is_registered={tok}), tok)
        self.assertEqual(ids.validate_token(tok, is_registered=lambda t: t == tok), tok)

    def test_token_format_errors(self):
        good = ids.token_key(_mk_token("ABCDEFGHJKMN"))
        cases = [good[:-1], good + "0", good[:5] + "U" + good[6:], 123, None, "dh-"]
        for raw in cases:
            with self.assertRaises(ids.IdentifierError) as ctx:
                ids.validate_token(raw)
            self.assertEqual(ctx.exception.code, "format", f"raw={raw!r}")
            self.assertIn("格式", str(ctx.exception))

    def test_token_check_digits_rejects_bad(self):
        for body in ("SHORT", "ABCDEFGHJKMU", "ABCDEFGHJKMNX", None):
            with self.assertRaises(ValueError):
                ids.token_check_digits(body)


class JobIdTest(unittest.TestCase):
    def test_new_job_id_shape_and_roundtrip(self):
        seen = set()
        for _ in range(30):
            jid = ids.new_job_id()
            self.assertRegex(jid, JOB_RE)
            self.assertEqual(ids.validate_job_id(jid), jid)
            seen.add(ids.job_key(jid))
        self.assertEqual(len(seen), 30, "随机体碰撞概率可忽略, 30 次应全不同")

    def test_job_check_detects_errors(self):
        for _ in range(12):
            body = ids.job_key(ids.new_job_id())[:7]
            key = body + ids.job_check_char(body)
            self.assertEqual(ids._damm_state(key), 0)
            for pos in range(8):
                ch = key[pos]
                mut = key[:pos] + ("0" if ch != "0" else "1") + key[pos + 1:]
                self.assertNotEqual(ids._damm_state(mut), 0, f"单字符错漏检: {key} -> {mut}")
                if pos < 7 and key[pos] != key[pos + 1]:
                    swap = key[:pos] + key[pos + 1] + key[pos] + key[pos + 2:]
                    self.assertNotEqual(ids._damm_state(swap), 0, f"相邻换位漏检: {key} -> {swap}")

    def test_job_lenient_normalization(self):
        jid = _mk_job("0123456")
        compact = ids.job_key(jid)
        self.assertEqual(ids.validate_job_id(jid), jid)
        noisy = " " + jid.replace("-", "  ").replace("0", "o").replace("1", "l").lower()
        self.assertEqual(ids.validate_job_id(noisy), jid)
        self.assertEqual(ids.validate_job_id(compact), jid)
        self.assertEqual(ids.format_job_id(compact), jid)

    def test_job_format_errors(self):
        key = ids.job_key(ids.new_job_id())
        for raw in (key[:-1], key + "0", key[:3] + "U" + key[4:], "k7m2-x9q", 42, None):
            with self.assertRaises(ids.IdentifierError) as ctx:
                ids.validate_job_id(raw)
            self.assertEqual(ctx.exception.code, "format", f"raw={raw!r}")
            self.assertIn("格式", str(ctx.exception))
        bad_body = "ABCDEF" + "I"
        with self.assertRaises(ValueError):
            ids.job_check_char(bad_body)

    def test_damm_table_is_tas(self):
        table = ids._DAMM
        n = len(ids.ALPHABET)
        self.assertEqual(len(table), n)
        for row in table:
            self.assertEqual(len(row), n)
            self.assertEqual(sorted(row), list(range(n)), "每行必须是 0..31 的排列")
        for col in range(n):
            self.assertEqual(sorted(table[r][col] for r in range(n)), list(range(n)), "每列必须是排列")
        for a in range(n):
            for b in range(n):
                for c in range(n):
                    if b != c:
                        self.assertNotEqual(
                            table[table[a][b]][c], table[table[a][c]][b],
                            f"TAS 性质被破坏: a={a} b={b} c={c}",
                        )

    def test_resolve_exact_hit(self):
        jid = _mk_job("ABCDEFG")
        other = _mk_job("MNPQRST")
        exact, cands = ids.resolve_job_id(jid.lower().replace("-", " "), [jid, other])
        self.assertEqual(exact, jid)
        self.assertEqual(cands, [])

    def test_resolve_near_candidates(self):
        jid = _mk_job("ABCDEFG")
        compact = ids.job_key(jid)
        d1 = "0" + compact[1:]
        exact, cands = ids.resolve_job_id(d1, [jid])
        self.assertIsNone(exact)
        self.assertEqual(cands, [jid])
        d3 = ("0" if compact[0] != "0" else "1") + ("0" if compact[1] != "0" else "1") + \
             ("0" if compact[2] != "0" else "1") + compact[3:]
        exact, cands = ids.resolve_job_id(d3, [jid])
        self.assertIsNone(exact)
        self.assertNotIn(jid, cands)
        # 唯一前缀 -> 候选
        exact, cands = ids.resolve_job_id(compact[:4], [jid, _mk_job("ZZZZZZZ")])
        self.assertIsNone(exact)
        self.assertEqual(cands, [jid])

    def test_resolve_ambiguous_prefix(self):
        a, b = _mk_job("0000000"), _mk_job("0000001")
        shared = ids.job_key(a)[:2]
        self.assertEqual(ids.job_key(a)[:2], ids.job_key(b)[:2])
        exact, cands = ids.resolve_job_id(shared, [a, b])
        self.assertIsNone(exact)
        self.assertEqual(cands, [])

    def test_resolve_candidates_capped(self):
        known = ["AAAAAAA1", "AAAAAAA2", "AAAAAAA3", "AAAAAAA4"]
        exact, cands = ids.resolve_job_id("AAAAAAA0", known + ["bad", 123])
        self.assertIsNone(exact)
        self.assertEqual(len(cands), ids.MAX_CANDIDATES)
        self.assertTrue(all(re.match(JOB_RE, c) for c in cands))
        exact, cands10 = ids.resolve_job_id("AAAAAAA0", known, limit=10)
        self.assertIsNone(exact)
        self.assertEqual(len(cands10), ids.MAX_CANDIDATES, "limit>3 必须硬钳制到 3 条")
        self.assertEqual(ids.resolve_job_id("AAAAAAA0", known, limit=0), (None, []))
        self.assertEqual(ids.resolve_job_id("AAAAAAA0", known, limit=-5), (None, []))
        self.assertEqual(ids.resolve_job_id(12345, known), (None, []))


if __name__ == "__main__":
    unittest.main()