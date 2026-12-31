"""Offline unit tests for cpp-build-pipeline scripts (no qB, no network, no VS toolchain)."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import sys
import tarfile
import time
import types
import zipfile
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parents[2] / "tools"
BUILD_DIR = TOOLS_DIR / "build"
ACCEPTANCE_DIR = TOOLS_DIR / "acceptance"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


doctor = _load("aqb_build_doctor", BUILD_DIR / "doctor.py")
configure = _load("aqb_build_configure", BUILD_DIR / "configure.py")
package = _load("aqb_package", TOOLS_DIR / "package.py")
refresh = _load("aqb_refresh_offline_snapshot", BUILD_DIR / "refresh_offline_snapshot.py")
run_acceptance = _load("aqb_run_acceptance", ACCEPTANCE_DIR / "run_acceptance.py")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _offline_env(tmp_path: Path) -> dict:
    """Valid offline env.json fixture for check_env(); path checks use doctor.CPP_DIR."""
    env = {
        "os": "windows", "preset": "windows-msvc", "vcpkg_version": "2026-09-26",
        "baseline": doctor.EXPECTED_BASELINE, "build_dir": str(tmp_path / "build" / "windows-msvc"),
        "exe": str(tmp_path / "build" / "windows-msvc" / "auto-qb.exe"),
        "cmake": str(tmp_path / "cmake.exe"), "ninja": str(tmp_path / "ninja.exe"),
        "vcpkg_root": str(tmp_path / "vcpkg"), "toolchain_file": str(tmp_path / "tc.cmake"),
        "compiler": str(tmp_path / "cl.exe"), "dependency_source": "offline",
        "registry_source": "local-snapshot", "snapshot_sha256": "a" * 64,
        "snapshot_manifest": str(tmp_path / "SHA256SUMS"),
        "vcpkg_configuration": str(tmp_path / "vcpkg-configuration.json"),
        "prebuilt_deps": True, "prebuilt_prefix": str(tmp_path / "prebuilt"),
        "installed_bin": str(tmp_path / "prebuilt" / "bin"),
    }
    for key in ("cmake", "ninja", "vcpkg_root", "toolchain_file", "compiler"):
        Path(env[key]).touch()
    Path(env["vcpkg_configuration"]).touch()
    (tmp_path / "prebuilt" / "bin").mkdir(parents=True)
    (tmp_path / "prebuilt" / "bin" / "spdlog.dll").touch()
    manifest = tmp_path / "SHA256SUMS"
    manifest.write_text(f"{'a' * 64}  placeholder\n", encoding="utf-8")
    env["snapshot_sha256"] = _sha256(manifest.read_bytes())
    (tmp_path / "CMakePresets.json").write_text(
        json.dumps({"configurePresets": [{"name": "windows-msvc"}, {"name": "linux-release"}]}),
        encoding="utf-8")
    env_path = tmp_path / "build" / "windows-msvc" / "env.json"
    env_path.parent.mkdir(parents=True)
    env_path.write_text(json.dumps(env), encoding="utf-8")
    return env


def test_doctor_verify_offline_snapshot_tamper_and_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor, "OFFLINE_DIR", tmp_path)
    monkeypatch.setattr(doctor, "SNAPSHOT_MANIFEST", tmp_path / "SHA256SUMS")
    payload = b"payload-v1"
    (tmp_path / "downloads").mkdir()
    target = tmp_path / "downloads" / "sample.tar.gz"
    target.write_bytes(payload)
    (tmp_path / "SHA256SUMS").write_text(
        f"{_sha256(payload)}  downloads/sample.tar.gz\n", encoding="utf-8")
    doctor.verify_offline_snapshot()
    target.write_bytes(b"tampered")
    with pytest.raises(doctor.DoctorError, match="哈希不符"):
        doctor.verify_offline_snapshot()


@pytest.mark.parametrize("manifest, expected", [
    (f"{'a' * 64}  ../escape\n", "路径逃逸"),
    (f"{'a' * 64}  downloads/missing.tar.gz\n", "缺失文件"),
    ("not-a-hash  downloads/sample.tar.gz\n", "非法行"),
    ("", "没有任何校验条目"),
])
def test_doctor_verify_offline_snapshot_rejects_bad_manifest(tmp_path, monkeypatch,
                                                             manifest, expected):
    monkeypatch.setattr(doctor, "OFFLINE_DIR", tmp_path)
    monkeypatch.setattr(doctor, "SNAPSHOT_MANIFEST", tmp_path / "SHA256SUMS")
    (tmp_path / "downloads").mkdir()
    (tmp_path / "SHA256SUMS").write_text(manifest, encoding="utf-8")
    with pytest.raises(doctor.DoctorError, match=expected):
        doctor.verify_offline_snapshot()


def test_doctor_check_offline_reverifies_snapshot(tmp_path, monkeypatch):
    env = _offline_env(tmp_path)
    monkeypatch.setattr(doctor, "CPP_DIR", tmp_path)
    # No real prebuilt archive in this fixture; cache archive check is tested separately.
    monkeypatch.setattr(doctor, "PREBUILT_ARCHIVE", tmp_path / "no-prebuilt.tar.gz")
    calls = []
    monkeypatch.setattr(doctor, "verify_offline_snapshot",
                        lambda: calls.append("verified"))
    assert doctor.check_env("windows-msvc") == 0
    assert calls == ["verified"]


def test_doctor_check_offline_rejects_bad_snapshot_and_config(tmp_path, monkeypatch):
    env = _offline_env(tmp_path)
    env_path = tmp_path / "build" / "windows-msvc" / "env.json"
    monkeypatch.setattr(doctor, "CPP_DIR", tmp_path)
    monkeypatch.setattr(doctor, "PREBUILT_ARCHIVE", tmp_path / "no-prebuilt.tar.gz")

    def _boom():
        raise doctor.DoctorError("坏快照")

    monkeypatch.setattr(doctor, "verify_offline_snapshot", _boom)
    assert doctor.check_env("windows-msvc") == 1

    monkeypatch.setattr(doctor, "verify_offline_snapshot", lambda: None)
    env["snapshot_sha256"] = "b" * 64
    env_path.write_text(json.dumps(env), encoding="utf-8")
    assert doctor.check_env("windows-msvc") == 1

    env["snapshot_sha256"] = _sha256((tmp_path / "SHA256SUMS").read_bytes())
    env["vcpkg_configuration"] = str(tmp_path / "missing.json")
    env_path.write_text(json.dumps(env), encoding="utf-8")
    assert doctor.check_env("windows-msvc") == 1

    assert doctor.check_env("../escape") == 1


def test_doctor_rejects_preset_traversal(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor, "CPP_DIR", tmp_path)
    (tmp_path / "CMakePresets.json").write_text(
        json.dumps({"configurePresets": [{"name": "linux-release"}]}), encoding="utf-8")
    with pytest.raises(doctor.DoctorError, match="非法 preset"):
        doctor.validate_preset("../evil")
    with pytest.raises(doctor.DoctorError, match="未知 preset"):
        doctor.validate_preset("unknown")
    assert doctor.validate_preset("linux-release") == "linux-release"


def test_doctor_online_probe_targets_existing_baseline_file():
    assert doctor.BASELINE_URL.endswith(f"/{doctor.EXPECTED_BASELINE}/README.md")
    assert not doctor.BASELINE_URL.endswith("/vcpkg.json")


def test_offline_snapshot_hashes_match_canonical_git_blobs():
    """Cross-clone guard: .gitattributes enforces LF, CRLF in a working tree breaks SHA256SUMS."""
    import subprocess
    for line in doctor.SNAPSHOT_MANIFEST.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        expected, rel = line.split("  ", 1)
        if Path(rel).suffix.lower() in (".gz", ".zip", ".zst"):
            continue
        blob = subprocess.run(
            ["git", "-C", str(doctor.ROOT), "show", f"HEAD:src-cpp/vendor/vcpkg-offline/{rel}"],
            capture_output=True, check=True,
        ).stdout
        assert _sha256(blob) == expected, f"{rel} 与规范 LF blob 不符(CRLF 漂移)"


def test_doctor_verified_extract_detects_cache_tamper(tmp_path):
    archive = tmp_path / "bundle.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        data = b"original"
        info = tarfile.TarInfo("x64-windows/bin/spdlog.dll")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    root = tmp_path / "cache" / "prebuilt" / "x64-windows"
    doctor._verified_extract(archive, root, root.parent, force=True)
    assert doctor._cache_is_verified(archive, root)
    (root / "bin" / "spdlog.dll").write_bytes(b"tampered!!")
    assert not doctor._cache_is_verified(archive, root)
    doctor._verified_extract(archive, root, root.parent)
    assert (root / "bin" / "spdlog.dll").read_bytes() == b"original"
    assert doctor._cache_is_verified(archive, root)
    (root / "bin" / "extra.dll").write_bytes(b"injected")
    assert not doctor._cache_is_verified(archive, root)
    doctor._verified_extract(archive, root, root.parent)
    assert not (root / "bin" / "extra.dll").exists()
    assert doctor._cache_is_verified(archive, root)


def test_configure_cleanup_stale_parts_only_new(tmp_path):
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    old = downloads / "cmake-old.part"
    new = downloads / "cmake-new.part"
    old.write_bytes(b"old")
    new.write_bytes(b"new")
    now = time.time()
    os.utime(old, (now - 3600, now - 3600))
    os.utime(new, (now, now))
    configure.cleanup_stale_parts({"downloads_dir": str(downloads)}, now - 10)
    assert old.is_file()
    assert not new.exists()


def test_package_load_env_online_vs_offline(tmp_path):
    base = {
        "os": "windows", "preset": "windows-msvc",
        "installed_bin": str((tmp_path / "bin").resolve()),
        "build_dir": str((tmp_path / "build").resolve()),
        "exe": str((tmp_path / "auto-qb.exe").resolve()),
        "snapshot_sha256": "",
    }
    (tmp_path / "bin").mkdir()
    env_path = tmp_path / "env.json"
    env_path.write_text(json.dumps({**base, "dependency_source": "online"}), encoding="utf-8")
    assert package.load_env(str(env_path))["dependency_source"] == "online"
    env_path.write_text(json.dumps({**base, "dependency_source": "offline"}), encoding="utf-8")
    with pytest.raises(ValueError, match="snapshot_sha256"):
        package.load_env(str(env_path))


def test_package_verify_archive_rejects_forbidden_member(tmp_path, monkeypatch):
    names = ["bin/auto-qb.exe", "VERSION", "README.txt", "THIRD-PARTY-NOTICES.md",
             "static/index.html", "config.yml"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in names:
            zf.writestr(name, "forbidden" if name == "config.yml" else "payload")
    archive = tmp_path / "pkg.zip"
    archive.write_bytes(buf.getvalue())
    entries = {name: (b"payload", False) for name in names}
    monkeypatch.setattr(package, "VERSION", "0.2.0")
    monkeypatch.setattr(package, "_run_version", lambda *a, **kw: "auto-qb 0.2.0")
    with pytest.raises(ValueError, match="refusing to bundle forbidden path: config.yml"):
        package.verify_archive(archive, entries, "windows", "auto-qb.exe", extract_smoke=False)


def test_package_collect_runtime_libs_and_targz_roundtrip(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("fmt.dll", "fmtd.dll", "spdlog.dll", "msys2-runtime.dll",
                 "cygwin1.dll", "fmt.debug.dll"):
        (bin_dir / name).write_bytes(name.encode("utf-8"))
    wins = package.collect_runtime_libs(bin_dir, "windows")
    assert sorted(p.name for p in wins) == ["fmt.dll", "spdlog.dll"]

    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    for name in ("libspdlog.so", "libspdlog.so.1", "libspdlog.so.1.17.0",
                 "libspdlog.debug.so", "libspdlog.a"):
        (lib_dir / name).write_bytes(name.encode("utf-8"))
    lins = package.collect_runtime_libs(lib_dir, "linux")
    assert sorted(p.name for p in lins) == [
        "libspdlog.so", "libspdlog.so.1", "libspdlog.so.1.17.0"]

    entries = {"bin/auto-qb.exe": (b"exe", False), "VERSION": (b"0.2.0\n", False),
               "README.txt": (b"readme", False),
               "THIRD-PARTY-NOTICES.md": (b"notices", False)}
    archive = tmp_path / "pkg.tar.gz"
    package.write_targz(archive, entries)
    monkeypatch.setattr(package, "_run_version", lambda *a, **kw: "auto-qb 0.2.0")
    info = package.verify_archive(archive, entries, "windows", "auto-qb.exe", extract_smoke=True)
    assert info["members"] == len(entries)
    assert info["crc_check"] == "ok"
    assert info["extract_version_smoke"] == "auto-qb 0.2.0"


def test_package_https_gate_and_extension_drives_format(tmp_path, monkeypatch):
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    (build_dir / "CMakeCache.txt").write_text(
        "AUTO_QB_HTTPS_ENABLED:INTERNAL=OFF\n", encoding="utf-8")
    online_env = {"build_dir": str(build_dir), "dependency_source": "online"}
    with pytest.raises(ValueError, match="--allow-insecure-http"):
        package._check_https_gate(online_env, allow_insecure_http=False)
    package._check_https_gate(online_env, allow_insecure_http=True)
    package._check_https_gate({**online_env, "dependency_source": "offline"},
                              allow_insecure_http=False)

    bin_dir = tmp_path / "windows-bin"
    bin_dir.mkdir()
    (bin_dir / "spdlog.dll").write_bytes(b"dll")
    exe = bin_dir / "auto-qb.exe"
    exe.write_bytes(b"exe")
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<html/>", encoding="utf-8")
    notices = tmp_path / "NOTICES.md"
    notices.write_text("notices", encoding="utf-8")
    monkeypatch.setattr(package, "STATIC_DIR", static)
    monkeypatch.setattr(package, "NOTICES_SOURCE", notices)
    monkeypatch.setattr(package, "_run_version", lambda *a, **kw: "auto-qb 0.2.0")
    env = {"os": "windows", "preset": "windows-msvc", "installed_bin": str(bin_dir),
           "build_dir": str(build_dir), "exe": str(exe), "snapshot_sha256": "",
           "dependency_source": "offline"}
    out = tmp_path / "deploy.tar.gz"
    result = package.package(env, str(out))
    assert result["archive"] == str(out)
    assert not zipfile.is_zipfile(out)
    with tarfile.open(out, "r:gz") as tf:
        assert "bin/auto-qb.exe" in tf.getnames()


def test_acceptance_context_report_dir_boundary(tmp_path, monkeypatch):
    env = {
        "os": "windows", "preset": "windows-msvc",
        "installed_bin": str((tmp_path / "bin").resolve()),
        "build_dir": str((tmp_path / "build").resolve()),
        "exe": str((tmp_path / "auto-qb.exe").resolve()),
        "snapshot_sha256": "",
    }
    (tmp_path / "bin").mkdir()
    (tmp_path / "auto-qb.exe").touch()
    # 白名单端口校验由 guard 从物理 qB 环境派生；CI 无真机 EXE，给测试注入假环境。
    # guard.__getattr__ 会把派生常量回填进模块 globals，须一并交给 monkeypatch 还原。
    fake_env = {
        "primary": 56589, "secondary": 56590,
        "image_prefix": "C:\\Programs\\qBittorrent-testing", "exe": {}, "bt_listen": {},
    }
    guard = run_acceptance.guard
    monkeypatch.setattr(guard, "_ENV_CACHE", {"env": fake_env})
    for attr, value in (
        ("_ENV", fake_env),
        ("WHITELIST_PORTS", (56589, 56590)),
        ("IMAGE_PREFIXES", (fake_env["image_prefix"],)),
        ("EXE", {}),
        ("BT_LISTEN_PORTS", frozenset()),
    ):
        monkeypatch.setattr(guard, attr, value, raising=False)
    with pytest.raises(ValueError, match="report_dir must stay under"):
        run_acceptance.Context.from_env(env, report_dir=tmp_path)
    ctx = run_acceptance.Context.from_env(env)
    assert ctx.save_root.is_dir()
    assert ctx.save_root.name.startswith("cpp-acceptance-seeds-")


def test_acceptance_http_json_sends_bearer_token(monkeypatch):
    seen = []

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"torrents": 10}'

    class _Opener:
        def open(self, req, timeout=10.0):
            seen.append(req.get_header("Authorization"))
            return _Resp()

    monkeypatch.setattr(run_acceptance, "OPENER", _Opener())
    assert run_acceptance.http_json("http://127.0.0.1:18080/api/status",
                                    token="secret-token") == {"torrents": 10}
    assert seen == ["Bearer secret-token"]


def test_acceptance_write_cfg_enables_token_auth(tmp_path):
    ctx = types.SimpleNamespace(port=56590)
    cfg = run_acceptance.write_cfg(ctx, tmp_path, 18080, rules=False, token="tok-123")
    text = cfg.read_text(encoding="utf-8")
    assert "skip_local_verify: false" in text
    assert 'token: "tok-123"' in text
    cfg2 = run_acceptance.write_cfg(ctx, tmp_path, 18081, rules=False)
    assert "skip_local_verify: true" in cfg2.read_text(encoding="utf-8")


def test_acceptance_tag_count_decodes_qb_bytes_and_handles_errors():
    class _Qb:
        def __init__(self, raw):
            self.raw = raw

        def _call(self, *a, **kw):
            if isinstance(self.raw, Exception):
                raise self.raw
            return self.raw

    assert run_acceptance.tag_count(_Qb(b'[{"hash":"a"},{"hash":"b"}]'), "t") == 2
    assert run_acceptance.tag_count(_Qb('[{"hash":"a"}]'), "t") == 1
    assert run_acceptance.tag_count(_Qb(b'{"error":"oops"}'), "t") == 0
    assert run_acceptance.tag_count(_Qb(RuntimeError("timeout")), "t") is None


def test_acceptance_sample_forwards_web_token(monkeypatch):
    seen = {"wait": [], "http": []}
    monkeypatch.setattr(run_acceptance, "memory", lambda pid: (1048576, 2097152))
    monkeypatch.setattr(run_acceptance, "cpu_seconds", lambda pid: 1.0)
    monkeypatch.setattr(run_acceptance.time, "sleep", lambda sec: None)
    monkeypatch.setattr(run_acceptance, "wait_status_count",
                        lambda base, target, timeout, token: seen["wait"].append(token) or (5000, 1.5))
    monkeypatch.setattr(run_acceptance, "http_json",
                        lambda url, timeout=10.0, token="": seen["http"].append(token) or {"ok": True})
    stats = run_acceptance.sample(types.SimpleNamespace(pid=42), "http://127.0.0.1:18080",
                                  seconds=0.0, p95_samples=1, status_target=5000,
                                  token="tok-xyz")
    assert seen["wait"] == ["tok-xyz"]
    assert seen["http"] == ["tok-xyz", "tok-xyz"]
    assert stats["sync_count"] == 5000


def test_acceptance_call_sites_pass_phase_token():
    import ast
    for rel, func_name, call_name in (
        ("acceptance/run_acceptance.py", "phase_idle", "sample"),
        ("acceptance/run_acceptance.py", "phase_full", "sample"),
        ("acceptance/measure_phases.py", "main", "steady_sample"),
    ):
        tree = ast.parse((ACCEPTANCE_DIR.parent / rel).read_text(encoding="utf-8"))
        func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == func_name)
        calls = [n for n in ast.walk(func)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == call_name]
        assert calls, f"{rel}:{func_name} missing {call_name}()"
        assert all(any(kw.arg == "token" for kw in c.keywords) for c in calls)


def test_acceptance_measure_tick_drift_uses_status_search_rev(monkeypatch):
    now = {"t": 0.0}
    status_seen: list[tuple[str, str]] = []
    stats_seen: list[tuple[str, str]] = []
    status_payloads: list[dict] = []
    seq = [{"search_rev": 1}, {"search_rev": 1}, {"search_rev": 2},
           {"search_rev": 2}, {"search_rev": 3}, {"search_rev": 3}]
    rule_tag = run_acceptance.b.RULE_TAG
    stat_count = 7

    def fake_perf():
        return now["t"]

    def fake_sleep(seconds):
        now["t"] += seconds

    def fake_http_json(url, timeout=10.0, token=""):
        if url.endswith("/api/status"):
            # status 按独立的调用序号回放原 seq 的 search_rev 序列, 不与 stats 调用混算。
            status_seen.append((url, token))
            payload = seq[min(len(status_seen) - 1, len(seq) - 1)]
            status_payloads.append(payload)
            return payload
        if url.split("?")[0].endswith("/api/stats"):
            stats_seen.append((url, token))
            return {"tag_counts": {rule_tag: stat_count}}
        assert False, f"unexpected URL: {url}"

    monkeypatch.setattr(run_acceptance.time, "perf_counter", fake_perf)
    monkeypatch.setattr(run_acceptance.time, "sleep", fake_sleep)
    monkeypatch.setattr(run_acceptance, "http_json", fake_http_json)
    drift = run_acceptance.measure_tick_drift(
        "http://127.0.0.1:1", "tok", period_s=2.0, duration_s=0.3, poll_interval=0.05)
    # 轮询分两路: /api/status 取 search_rev, /api/stats 取 tag_counts; 两路 URL 与 token
    # 都必须被正确使用, stats 调用不能再打乱 status 的序号计数。
    assert status_seen and stats_seen
    assert all(url.endswith("/api/status") for url, _ in status_seen)
    assert all(url.split("?")[0].endswith("/api/stats") and "detail=1" in url
               for url, _ in stats_seen)
    assert all(token == "tok" for _, token in status_seen)
    assert all(token == "tok" for _, token in stats_seen)
    assert [p["search_rev"] for p in status_payloads] == [p["search_rev"] for p in seq]
    assert drift["intervals"] == 2
    assert drift["max_drift_ms"] == 1900.0
    assert drift["tail_intervals_ms"] == [100.0, 100.0]
    # stats 载荷被 rule_tag_count 解析: 每个样本都拿到确定性计数, proxy 首末一致。
    assert [s["rule_tag_count"] for s in drift["samples"]] == [stat_count] * len(drift["samples"])
    assert drift["rule_proxy"]["first"] == stat_count
    assert drift["rule_proxy"]["last"] == stat_count

    # No search_rev transitions -> intervals 0 and max_drift_ms None (NOT_MEASURED).
    now["t"] = 0.0
    status_seen.clear()
    stats_seen.clear()

    def quiet_http_json(url, timeout=10.0, token=""):
        if url.endswith("/api/status"):
            status_seen.append((url, token))
            return {"search_rev": 1}
        if url.split("?")[0].endswith("/api/stats"):
            stats_seen.append((url, token))
            return {"tag_counts": {rule_tag: stat_count}}
        assert False, f"unexpected URL: {url}"

    monkeypatch.setattr(run_acceptance, "http_json", quiet_http_json)
    quiet = run_acceptance.measure_tick_drift(
        "http://127.0.0.1:1", "tok", period_s=2.0, duration_s=0.2, poll_interval=0.05)
    assert quiet["intervals"] == 0
    assert quiet["max_drift_ms"] is None
    assert status_seen and stats_seen
    assert all(token == "tok" for _, token in status_seen + stats_seen)


def test_acceptance_write_cfg_default_rules_tier(tmp_path):
    ctx = types.SimpleNamespace(port=56590)
    cfg = run_acceptance.write_cfg(ctx, tmp_path, 18082, rules=False,
                                   token="tok-default", default_rules=True)
    text = cfg.read_text(encoding="utf-8")
    assert "main_tick: 2S" in text
    assert "sync_interval: 2S" in text
    assert "max_tasks_per_tick: 20" in text
    envelope = run_acceptance.write_cfg(ctx, tmp_path, 18083, rules=True,
                                        token="tok-envelope")
    env_text = envelope.read_text(encoding="utf-8")
    assert "main_tick: 1S" in env_text
    assert "max_tasks_per_tick: 500" in env_text


def test_acceptance_run_thresholds_list_rows_and_not_measured(tmp_path):
    if str(ACCEPTANCE_DIR) not in sys.path:
        sys.path.insert(0, str(ACCEPTANCE_DIR))
    run_mod = _load("aqb_acceptance_run", ACCEPTANCE_DIR / "run.py")
    # List-form limits (D1 dual thresholds): same metric, min floor + max ceiling.
    ok = run_mod.compare("rules_default_5000", {"tags_per_s_default": 5.0},
                         run_mod.a.DEFAULT_RULES_THRESHOLDS)
    assert [(row["status"]) for row in ok] == ["PASS", "PASS"]
    too_high = run_mod.compare("rules_default_5000", {"tags_per_s_default": 14.43},
                               run_mod.a.DEFAULT_RULES_THRESHOLDS)
    assert [row["status"] for row in too_high] == ["PASS", "FAIL"]
    # Missing / empty stats are reported as NOT_MEASURED, including tick drift.
    empty = run_mod.compare("tick_drift", {}, run_mod.a.TICK_DRIFT_THRESHOLDS)
    assert [row["status"] for row in empty] == ["NOT_MEASURED"]
    report = {"phases": {"idle_10": {}, "full_5000": {}, "rules_5000": {},
                         "rules_default_5000": {"tick_drift": {"max_drift_ms": 5.0}}}}
    rows = run_mod.build_thresholds(report, 5000)
    metrics = {(row["phase"], row["metric"]) for row in rows}
    assert ("rules_default_5000", "tags_per_s_default") in metrics
    assert ("tick_drift", "max_drift_ms") in metrics
    assert all(row["phase"] != "rules_default_5000" for row in run_mod.build_thresholds(report, 10))


def test_verify_runs_all_seven_steps(tmp_path, monkeypatch):
    verify = _load("aqb_build_verify", BUILD_DIR / "verify.py")
    build_dir = tmp_path / "build" / "windows-msvc"
    build_dir.mkdir(parents=True)
    exe = build_dir / "auto-qb.exe"
    exe.write_bytes(b"exe")
    (build_dir / "env.json").write_text(json.dumps({
        "os": "windows", "preset": "windows-msvc", "installed_bin": str(build_dir),
        "build_dir": str(build_dir), "cmake": str(build_dir / "cmake.exe"),
        "exe": str(exe), "dependency_source": "offline", "registry_source": "local-snapshot",
    }), encoding="utf-8")
    py_init = tmp_path / "__init__.py"
    py_init.write_text('__version__ = "0.2.0"\n', encoding="utf-8")
    calls = []
    monkeypatch.setattr(verify, "CPP_DIR", tmp_path)
    monkeypatch.setattr(verify, "PY_INIT", py_init)
    monkeypatch.setattr(verify.doctor, "main", lambda args: calls.append("doctor") or 0)
    monkeypatch.setattr(verify.configure, "main", lambda args: calls.append("configure") or 0)
    monkeypatch.setattr(verify.configure, "injected_env", lambda env: {"PATH": ""})
    monkeypatch.setattr(verify, "run_step", lambda label, cmd, **kw: calls.append(label) or 0)
    monkeypatch.setattr(verify.subprocess, "run",
                        lambda *a, **kw: calls.append("version_smoke") or
                        types.SimpleNamespace(returncode=0, stdout="auto-qb 0.2.0", stderr=""))
    assert verify.main(["--preset", "windows-msvc"]) == 0
    assert calls == ["doctor", "configure", "build", "ctest", "verify_golden",
                     "dependency_guard", "version_smoke"]


def test_doctor_build_env_creates_binary_cache_online(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cpp_dir = tmp_path / "src-cpp"
    (cpp_dir / "build" / "windows-msvc").mkdir(parents=True)
    vcpkg = tmp_path / "vcpkg"
    (vcpkg / "scripts" / "buildsystems" / "vcpkg.cmake").parent.mkdir(parents=True)
    (vcpkg / "scripts" / "buildsystems" / "vcpkg.cmake").touch()
    manifest = cpp_dir / "vcpkg.json"
    manifest.write_bytes(b'{"name":"auto-qb"}')
    (cpp_dir / "CMakePresets.json").write_text(
        json.dumps({"configurePresets": [{"name": "windows-msvc"}]}), encoding="utf-8")
    detected = {
        "cmake": tmp_path / "cmake.exe", "ninja": tmp_path / "ninja.exe",
        "compiler": tmp_path / "cl.exe", "vcpkg_root": vcpkg, "dev_env": {},
    }
    monkeypatch.setattr(doctor, "CPP_DIR", cpp_dir)
    monkeypatch.setattr(doctor, "VCPKG_JSON", manifest)
    monkeypatch.setattr(doctor, "shared_cache_root", lambda: cache)
    monkeypatch.setattr(doctor, "read_baseline", lambda: doctor.EXPECTED_BASELINE)
    monkeypatch.setattr(doctor, "detect_windows", lambda: detected)
    monkeypatch.setattr(doctor, "detect_linux", lambda: detected)
    monkeypatch.setattr(doctor, "vcpkg_version", lambda _root: "2026-09-26")
    monkeypatch.setattr(doctor, "network_available", lambda: True)
    env = doctor.build_env(types.SimpleNamespace(preset="windows-msvc", triplet="",
                                                  online=False, offline=False))
    assert env["dependency_source"] == "online"
    binary_cache = Path(env["binary_cache"])
    assert binary_cache.is_dir()
    assert binary_cache == cache / "vcpkg-binary-cache"


def test_configure_stdio_reconfigures_for_cp1252(monkeypatch):
    calls = []

    class FakeStream:
        def reconfigure(self, **kw):
            calls.append(kw)

    monkeypatch.setattr(doctor.sys, "stdout", FakeStream())
    monkeypatch.setattr(doctor.sys, "stderr", FakeStream())
    doctor.configure_stdio()
    assert calls == [{"encoding": "utf-8", "errors": "replace"}] * 2


def test_capture_dev_env_normalizes_mixed_case_path(tmp_path, monkeypatch):
    vs = tmp_path / "VS"
    (vs / "Common7" / "Tools").mkdir(parents=True)
    (vs / "Common7" / "Tools" / "VsDevCmd.bat").touch()
    # GitHub Windows runner 的 `set` 输出用 Path（本机为 PATH），键名必须归一为大写。
    raw = "=C:=C:\\\r\nPath=C:\\VS\\VC\\Tools\\MSVC\\bin\\Hostx64\\x64;C:\\Windows\r\nVSCMD_ARG_TGT_ARCH=x64\r\n"
    monkeypatch.setattr(doctor, "run_text", lambda *a, **kw: (0, raw))
    dev_env = doctor.capture_dev_env(vs)
    assert dev_env["PATH"] == "C:\\VS\\VC\\Tools\\MSVC\\bin\\Hostx64\\x64;C:\\Windows"
    assert "Path" not in dev_env
    assert dev_env["VSCMD_ARG_TGT_ARCH"] == "x64"


def test_normalize_windows_path_keeps_order_dedupes_and_adds_system_dirs():
    sys_root = r"C:\Windows"
    raw = (r"C:\Program Files\Git\cmd;C:\Users\me\.local\bin;"
           r"C:\WINDOWS\System32;;C:\Program Files\Git\cmd")
    entries = doctor._normalize_windows_path(raw, sys_root).split(";")
    # The mixed-case System32 variant already satisfies the System32 requirement
    # (Windows lookup is case-insensitive); only Wbem and the system root are
    # prepended, originals keep their order and verbatim spelling.
    assert entries == [
        r"C:\Windows\System32\Wbem",
        sys_root,
        r"C:\Program Files\Git\cmd",
        r"C:\Users\me\.local\bin",
        r"C:\WINDOWS\System32",
    ]
    # An empty PATH yields only the system dirs, in canonical order.
    assert doctor._normalize_windows_path(";;", sys_root).split(";") == [
        r"C:\Windows\System32", r"C:\Windows\System32\Wbem", sys_root,
    ]


def test_capture_dev_env_passes_normalized_env_without_mutating_global(tmp_path, monkeypatch):
    vs = tmp_path / "VS"
    (vs / "Common7" / "Tools").mkdir(parents=True)
    (vs / "Common7" / "Tools" / "VsDevCmd.bat").touch()
    original_path = r"C:\Program Files\Git\cmd;C:\Users\me\.local\bin"
    monkeypatch.setenv("PATH", original_path)
    seen: dict[str, object] = {}
    monkeypatch.setattr(
        doctor, "run_text",
        lambda *a, **kw: seen.update(kw) or (0, "PATH=x\r\n"))
    dev_env = doctor.capture_dev_env(vs)
    assert dev_env["PATH"] == "x"
    if os.name == "nt":
        child_env = seen["env"]
        assert isinstance(child_env, dict)
        sys_root = next((v for k, v in os.environ.items()
                         if k.upper() == "SYSTEMROOT"), r"C:\Windows").rstrip("\\")
        entries = child_env["PATH"].split(";")
        assert entries[:3] == [
            f"{sys_root}\\System32", f"{sys_root}\\System32\\Wbem", sys_root,
        ]
        assert entries[3:] == [r"C:\Program Files\Git\cmd", r"C:\Users\me\.local\bin"]
        # The current process PATH is untouched; the child env is an independent copy.
        assert os.environ["PATH"] == original_path
        child_env["PATH"] = "mutated"
        assert os.environ["PATH"] == original_path
    else:
        # Non-Windows: inherit the parent environment unchanged.
        assert seen["env"] is None


def test_capture_dev_env_stripped_path_still_resolves_sdk(tmp_path, monkeypatch):
    # 不再真跑 vswhere / VsDevCmd.bat: 真实 VS 探测会在 sidefx 守卫记两条越界 POPEN。
    # 仿同文件另两个 capture_dev_env 用例: 假 VS 目录 + monkeypatch run_text, 仍校验
    # stripped PATH 下 SDK 键透传到子进程环境; 子进程 PATH 归一化由另两个用例断言。
    vs = tmp_path / "VS"
    (vs / "Common7" / "Tools").mkdir(parents=True)
    (vs / "Common7" / "Tools" / "VsDevCmd.bat").touch()
    monkeypatch.setenv("PATH", r"C:\Program Files\Git\cmd;C:\Users\me\.local\bin")
    fake_env = {
        "WINDOWSSDKDIR": r"C:\Program Files (x86)\Windows Kits\10",
        "PATH": r"C:\Windows\System32;C:\Windows\System32\Wbem;C:\Windows",
    }
    monkeypatch.setattr(
        doctor, "run_text",
        lambda *a, **kw: (0, "\n".join(f"{k}={v}" for k, v in fake_env.items())))
    dev_env = doctor.capture_dev_env(vs)
    assert "WINDOWSSDKDIR" in dev_env or "WINDOWSSDKVERSION" in dev_env, (
        f"SDK keys missing under stripped PATH: "
        f"{sorted(k for k in dev_env if 'SDK' in k)}")


def test_configure_online_clears_stale_offline_manifest_mode(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(configure.subprocess, "run",
                        lambda cmd, **kw: seen.update(cmd=cmd, env=kw["env"]) or
                        types.SimpleNamespace(returncode=0))
    env = {
        "os": "windows", "preset": "windows-msvc", "cmake": str(tmp_path / "cmake.exe"),
        "ninja": str(tmp_path / "ninja.exe"), "installed_bin": str(tmp_path / "bin"),
        "toolchain_file": str(tmp_path / "vcpkg.cmake"), "vcpkg_root": str(tmp_path / "vcpkg"),
        "manifest_dir": str(tmp_path / "manifest"), "binary_cache": str(tmp_path / "cache"),
        "dependency_source": "online", "registry_source": "github", "dev_env": {},
    }
    assert configure.cmake_configure(env, []) == 0
    assert f"-DCMAKE_TOOLCHAIN_FILE={env['toolchain_file']}" in seen["cmd"]
    assert "-U" in seen["cmd"] and "VCPKG_MANIFEST_MODE" in seen["cmd"]
    assert "-U" in seen["cmd"] and "CMAKE_PREFIX_PATH" in seen["cmd"]
    assert "-DVCPKG_MANIFEST_MODE=OFF" not in seen["cmd"]
    assert seen["env"]["PYTHONIOENCODING"] == "utf-8"


def _write(path: Path, data: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


def _fake_stage(stage: Path, source: Path, *, newline: str = "\r\n") -> None:
    """A tiny stand-in for cmake --install output plus the portfile's copyright inputs."""
    _write(stage / "include/simdjson.h", "/* amalgamated */\n#ifndef SIMDJSON_H\n")
    _write(stage / "bin/simdjson.dll", b"MZ-fake")
    _write(stage / "lib/simdjson.lib", b"!<arch>")
    head = 'get_filename_component(_IMPORT_PREFIX "${CMAKE_CURRENT_LIST_FILE}" PATH)'
    step = 'get_filename_component(_IMPORT_PREFIX "${_IMPORT_PREFIX}" PATH)'
    _write(
        stage / "lib/cmake/simdjson/simdjsonTargets.cmake",
        newline.join(
            [
                "# Generated by CMake", head, step, step, step, 'if(_IMPORT_PREFIX STREQUAL "/")',
                '  set(_IMPORT_PREFIX "")', "endif()", ""
            ]
        )
    )
    _write(
        stage / "lib/cmake/simdjson/simdjsonTargets-release.cmake",
        f'  IMPORTED_IMPLIB_RELEASE "${{_IMPORT_PREFIX}}/lib/simdjson.lib"{newline}'
    )
    _write(
        stage / "lib/cmake/simdjson/simdjson-config.cmake",
        f'if("ON"){newline}  find_dependency(Threads){newline}endif(){newline}'
    )
    _write(stage / "lib/cmake/simdjson/simdjson-config-version.cmake", f'set(PACKAGE_VERSION "9.9.9"){newline}')
    _write(
        stage / "lib/pkgconfig/simdjson.pc",
        newline.join(
            [
                "prefix=C:/fake/stage/x64-windows", "includedir=${prefix}/include", "libdir=${prefix}/lib", "",
                "Name: simdjson", "Version: 9.9.9", "Cflags: -I${includedir} -DSIMDJSON_THREADS_ENABLED=1",
                "Libs: -L${libdir} -lsimdjson", "", ""
            ]
        )
    )
    _write(
        source / "src/to_chars.cpp", "int x;\n/*!\nZmij: https://github.com/vitaut/zmij\n"
        "Copyright (c) 2025 - present, Victor Zverovich\n*/\nint y;\n"
    )
    for rel, text in (
        ("LICENSE", "Apache text\n"), ("LICENSE-MIT",
                                       "MIT text\n"), ("include/simdjson/nonstd/string_view.hpp", "boost header\n"),
        ("include/simdjson/internal/instruction_set.h", "bsd header\n")
    ):
        _write(source / rel, text)


def test_refresh_pack_archive_is_deterministic(tmp_path):
    def make_tree(root: Path, *, order: list[str], stamp: float) -> None:
        for rel in order:
            path = root / "x64-windows" / rel
            if rel.endswith("/"):
                path.mkdir(parents=True, exist_ok=True)
            else:
                _write(path, rel.encode("utf-8"))
        for path in root.rglob("*"):
            os.utime(path, (stamp, stamp))

    files = [
        "bin/", "bin/simdjson.dll", "include/", "include/simdjson.h", "lib/pkgconfig/simdjson.pc", "share/",
        "share/simdjson/", "share/simdjson/copyright", "share/empty-dir/"
    ]
    first, second = tmp_path / "a", tmp_path / "b"
    make_tree(first, order=files, stamp=1_700_000_000.0)
    make_tree(second, order=list(reversed(files)), stamp=1_800_000_000.5)
    packed = refresh.pack_archive(first / "x64-windows")
    assert packed == refresh.pack_archive(second / "x64-windows")

    facts = refresh.inspect_archive(packed)
    assert facts["sorted"] and facts["safe_paths"]
    assert facts["mtimes"] == [refresh.FIXED_MTIME]
    assert facts["owners"] == [(0, 0, "", "")]
    assert facts["names"][0] == "x64-windows"
    assert "x64-windows/share/empty-dir" in facts["names"]
    assert facts["files"]["x64-windows/bin/simdjson.dll"] == b"bin/simdjson.dll"
    assert packed[:4] == b"\x1f\x8b\x08\x00"  # no FNAME flag, no wall-clock time in the gzip header
    with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as tf:
        modes = {m.name: m.mode for m in tf.getmembers()}
        assert modes["x64-windows/bin/simdjson.dll"] == 0o755
        assert modes["x64-windows/include/simdjson.h"] == 0o644
        assert modes["x64-windows/share/simdjson"] == 0o755
        out = tmp_path / "out"
        tf.extractall(out, filter="data")  # the filter doctor uses must accept the layout
    assert (out / "x64-windows/bin/simdjson.dll").read_bytes() == b"bin/simdjson.dll"


def test_refresh_portfile_postprocess_matches_vcpkg_layout(tmp_path):
    stage, source = tmp_path / "stage/x64-windows", tmp_path / "src/simdjson-9.9.9"
    _fake_stage(stage, source)
    written = refresh.apply_portfile_postprocess(stage, source)
    assert written == {
        "share/simdjson/simdjsonTargets.cmake", "share/simdjson/simdjsonTargets-release.cmake",
        "share/simdjson/simdjson-config.cmake", "share/simdjson/simdjson-config-version.cmake",
        "share/simdjson/copyright"
    }
    assert not (stage / "lib/cmake").exists()
    assert sorted(p.name for p in (stage / "share/simdjson").iterdir()) == [
        "copyright", "simdjson-config-version.cmake", "simdjson-config.cmake", "simdjsonTargets-release.cmake",
        "simdjsonTargets.cmake"
    ]

    header = (stage / "include/simdjson.h").read_bytes()
    assert header == refresh.DLL_MACRO_BLOCK + b"/* amalgamated */\n#ifndef SIMDJSON_H\n"
    assert refresh.prepend_dll_macro(header) == header  # idempotent

    targets = (stage / "share/simdjson/simdjsonTargets.cmake").read_bytes()
    assert targets.count(b"get_filename_component(_IMPORT_PREFIX") == 3
    assert targets.count(b"\r\n") == targets.count(b"\n")  # the generated file keeps its CRLF style
    assert (stage / "share/simdjson/simdjsonTargets-release.cmake").read_bytes() == \
        b'  IMPORTED_IMPLIB_RELEASE "${_IMPORT_PREFIX}/lib/simdjson.lib"\r\n'

    # Same shape as the vcpkg-built *.pc files already in the archive (CRLF, quoted -I/-L).
    assert (stage / "lib/pkgconfig/simdjson.pc").read_bytes() == (
        b"prefix=${pcfiledir}/../..\r\nincludedir=${prefix}/include\r\nlibdir=${prefix}/lib\r\n\r\n"
        b"Name: simdjson\r\nVersion: 9.9.9\r\nCflags: \"-I${includedir}\" -DSIMDJSON_THREADS_ENABLED=1\r\n"
        b"Libs: \"-L${libdir}\" -lsimdjson\r\n\r\n\r\n"
    )
    fixed_lf = refresh.fix_pkgconfig((stage / "lib/pkgconfig/simdjson.pc").read_bytes().decode())
    assert "\r" not in fixed_lf and fixed_lf.startswith("prefix=${pcfiledir}/../..\nincludedir=")
    # Like vcpkg's rewrite it is a one-shot transform: re-running only appends blank lines.
    assert refresh.fix_pkgconfig(fixed_lf).rstrip() == fixed_lf.rstrip()

    copyright_text = (stage / "share/simdjson/copyright").read_text(encoding="utf-8")
    assert copyright_text.startswith(
        "/*!\nZmij: https://github.com/vitaut/zmij\n"
        "Copyright (c) 2025 - present, Victor Zverovich\n*/\n\n"
    )
    for marker in (
        "LICENSE:\n\nApache text\n\n", "LICENSE-MIT:\n\nMIT text\n\n", "string_view.hpp:\n\nboost header\n\n",
        "instruction_set.h:\n\nbsd header\n\n"
    ):
        assert marker in copyright_text
    offsets = [copyright_text.index(m) for m in ("LICENSE:", "LICENSE-MIT:", "string_view.hpp:", "instruction_set.h:")]
    assert offsets == sorted(offsets)


def test_refresh_import_prefix_chain_handles_lf_and_requires_exactly_one_block(tmp_path):
    head = b'get_filename_component(_IMPORT_PREFIX "${CMAKE_CURRENT_LIST_FILE}" PATH)'
    step = b'get_filename_component(_IMPORT_PREFIX "${_IMPORT_PREFIX}" PATH)'
    lf, count = refresh.rewrite_import_prefix_chain(
        b"x\n" + head + b"\n" + step + b"\n" + step + b"\n" + step + b"\ny\n"
    )
    assert count == 1
    assert lf == b"x\n" + head + b"\n" + step + b"\n" + step + b"\ny\n"
    assert refresh.rewrite_import_prefix_chain(b"no chain here\n") == (b"no chain here\n", 0)

    stage, source = tmp_path / "stage/x64-windows", tmp_path / "src"
    _fake_stage(stage, source)
    (stage / "lib/cmake/simdjson/simdjsonTargets.cmake").write_bytes(b"/* chain removed */\n")
    with pytest.raises(refresh.RefreshError, match="_IMPORT_PREFIX"):
        refresh.apply_portfile_postprocess(stage, source)


def test_refresh_pkgconfig_rewrite_rejects_bad_input():
    with pytest.raises(refresh.RefreshError, match="prefix"):
        refresh.fix_pkgconfig("Name: simdjson\n")  # no prefix line at all
    with pytest.raises(refresh.RefreshError, match="prefix"):
        refresh.fix_pkgconfig("prefix=/a\nprefix=/b\n")  # two prefix lines
    with pytest.raises(refresh.RefreshError, match="非法行"):
        refresh.fix_pkgconfig("prefix=/a\nLibs: -L${libdir} -la\nstray token line\n")


def test_refresh_merge_replaces_owned_paths_and_rejects_unknown_ones(tmp_path):
    tree, stage = tmp_path / "tree/x64-windows", tmp_path / "stage/x64-windows"
    _write(tree / "bin/spdlog.dll", b"kept")
    _write(tree / "bin/simdjson.dll", b"stale dll")
    _write(tree / "include/simdjson.h", b"stale header")
    _write(tree / "share/simdjson/stale.cmake", b"stale")
    _write(tree / "lib/cmake/simdjson/old-layout.cmake", b"stale")
    _fake_stage(stage, tmp_path / "src")
    added = refresh.merge_stage_into_tree(tree, stage)
    assert sorted(added) == sorted(
        [
            "bin/simdjson.dll", "include/simdjson.h", "lib/simdjson.lib", "lib/pkgconfig/simdjson.pc",
            "lib/cmake/simdjson/simdjson-config-version.cmake", "lib/cmake/simdjson/simdjson-config.cmake",
            "lib/cmake/simdjson/simdjsonTargets-release.cmake", "lib/cmake/simdjson/simdjsonTargets.cmake"
        ]
    )
    assert (tree / "bin/spdlog.dll").read_bytes() == b"kept"
    assert (tree / "bin/simdjson.dll").read_bytes() == b"MZ-fake"
    assert (tree / "include/simdjson.h").read_bytes().startswith(b"/* amalgamated")
    assert not (tree / "share/simdjson").exists()  # stale leftovers are dropped, not merged
    assert (tree / "lib/cmake/simdjson/simdjsonTargets.cmake").read_bytes() == \
        (stage / "lib/cmake/simdjson/simdjsonTargets.cmake").read_bytes()

    _write(stage / "bin/simdjson-extra.txt", b"?")
    with pytest.raises(refresh.RefreshError, match="OWNED_PATH_PATTERNS"):
        refresh.merge_stage_into_tree(tree, stage)


def test_refresh_sha256sums_covers_known_snapshot_files_sorted(tmp_path):
    for rel in (
        "THIRD-PARTY-NOTICES.md", "downloads/biojppm-ryml-v0.16.0.tar.gz", "downloads/CLIUtils-CLI11-v2.7.2.tar.gz",
        "installed-x64-windows-release.tar.gz", "overlay-ports/ryml/portfile.cmake",
        "overlay-ports/vcpkg-cmake-config/copyright", "overlay-ports/vcpkg-cmake/vcpkg.json",
        "registry-989f0631.tar.gz", "vcpkg-configuration.template.json", "SHA256SUMS"
    ):
        _write(tmp_path / rel, rel.encode("utf-8"))
    text = refresh.render_sha256sums(tmp_path)
    rels = [line.split("  ", 1)[1] for line in text.splitlines()]
    assert rels == sorted(rels)  # byte order on every platform, not Windows case-folded order
    assert rels[0] == "THIRD-PARTY-NOTICES.md"
    assert rels[1] == "downloads/CLIUtils-CLI11-v2.7.2.tar.gz"
    assert "SHA256SUMS" not in rels and text.endswith("\n") and "\r" not in text
    for line in text.splitlines():
        digest, rel = line.split("  ", 1)
        assert digest == _sha256(rel.encode("utf-8"))
    override = refresh.render_sha256sums(tmp_path, {"installed-x64-windows-release.tar.gz": b"new archive"})
    assert f"{_sha256(b'new archive')}  installed-x64-windows-release.tar.gz" in override
    assert override != text

    # New archives under downloads/ / overlay-ports/ are picked up; anything else is refused.
    _write(tmp_path / "downloads/new-port-v1.0.0.tar.gz", b"new")
    assert "downloads/new-port-v1.0.0.tar.gz" in refresh.render_sha256sums(tmp_path)
    (tmp_path / "downloads/new-port-v1.0.0.tar.gz").unlink()
    _write(tmp_path / "stray.txt", b"?")
    with pytest.raises(refresh.RefreshError, match="stray.txt"):
        refresh.render_sha256sums(tmp_path)
    (tmp_path / "stray.txt").unlink()
    _write(tmp_path / "downloads/tool.zip.part", b"?")
    with pytest.raises(refresh.RefreshError, match="tool.zip.part"):
        refresh.render_sha256sums(tmp_path)
    (tmp_path / "downloads/tool.zip.part").unlink()
    (tmp_path / "registry-989f0631.tar.gz").unlink()
    with pytest.raises(refresh.RefreshError, match="registry 归档"):
        refresh.render_sha256sums(tmp_path)
    (tmp_path / "vcpkg-configuration.template.json").unlink()
    with pytest.raises(refresh.RefreshError, match="必备条目"):
        refresh.render_sha256sums(tmp_path)


def test_refresh_manifest_and_notice_gates(tmp_path):
    manifest = json.loads((doctor.CPP_DIR / "vcpkg.json").read_text(encoding="utf-8"))
    version = refresh.simdjson_version(manifest)
    assert version
    assert refresh.simdjson_version(
        {
            "dependencies": ["simdjson"],
            "overrides": [{
                "name": "spdlog",
                "version-semver": "1.2.3"
            }, {
                "name": "simdjson",
                "version": version
            }]
        }
    ) == version
    with pytest.raises(refresh.RefreshError, match="dependencies"):
        refresh.simdjson_version({"dependencies": ["spdlog"], "overrides": [{"name": "simdjson", "version": "1"}]})
    with pytest.raises(refresh.RefreshError, match="恰好"):
        refresh.simdjson_version(
            {
                "dependencies": ["simdjson"],
                "overrides": [{
                    "name": "simdjson",
                    "version": "1",
                    "version-semver": "1"
                }]
            }
        )

    notices = doctor.OFFLINE_DIR / "THIRD-PARTY-NOTICES.md"
    refresh.require_notice_row(notices, version)  # the real inventory lists it at the pinned version
    with pytest.raises(refresh.RefreshError, match="THIRD-PARTY-NOTICES"):
        refresh.require_notice_row(notices, "0.0.1")
    partial = tmp_path / "THIRD-PARTY-NOTICES.md"
    partial.write_text(
        notices.read_text(encoding="utf-8").replace("simdjson.dll", "x.dll"), encoding="utf-8", newline="\n"
    )
    with pytest.raises(refresh.RefreshError, match="simdjson.dll"):
        refresh.require_notice_row(partial, version)


def test_refresh_archive_carries_pinned_simdjson():
    """Repository guard: the checked-in prebuilt tree holds the manifest's simdjson in the
    vcpkg layout, the archive is deterministic, and SHA256SUMS still describes every file."""
    manifest = json.loads((doctor.CPP_DIR / "vcpkg.json").read_text(encoding="utf-8"))
    version = refresh.simdjson_version(manifest)
    source = doctor.OFFLINE_DIR / "downloads" / f"simdjson-simdjson-v{version}.tar.gz"
    assert refresh.verify_source_provenance(doctor.REGISTRY_ARCHIVE, source, version) == \
        hashlib.sha512(source.read_bytes()).hexdigest()
    with pytest.raises(refresh.RefreshError, match="registry port"):
        refresh.verify_source_provenance(doctor.REGISTRY_ARCHIVE, source, "0.0.1")

    facts = refresh.inspect_archive(doctor.PREBUILT_ARCHIVE.read_bytes())
    files = facts["files"]
    assert facts["sorted"] and facts["safe_paths"]
    assert facts["mtimes"] == [refresh.FIXED_MTIME]
    assert facts["owners"] == [(0, 0, "", "")]
    assert files["x64-windows/include/simdjson.h"].startswith(refresh.DLL_MACRO_BLOCK)
    assert files["x64-windows/include/simdjson.h"].count(b"#define SIMDJSON_USING_WINDOWS_DYNAMIC_LIBRARY") == 1
    pc = files["x64-windows/lib/pkgconfig/simdjson.pc"].decode("utf-8")
    assert "prefix=${pcfiledir}/../..\r\n" in pc and f"Version: {version}\r\n" in pc
    assert "Cflags: \"-I${includedir}\" -DSIMDJSON_THREADS_ENABLED=1\r\n" in pc
    assert "Libs: \"-L${libdir}\" -lsimdjson\r\n" in pc
    assert files["x64-windows/share/simdjson/simdjsonTargets.cmake"].decode("utf-8").count(
        "get_filename_component(_IMPORT_PREFIX"
    ) == 3
    assert files["x64-windows/share/simdjson/simdjsonTargets-release.cmake"].decode("utf-8").count(
        "${_IMPORT_PREFIX}/bin/simdjson.dll"
    ) == 2  # IMPORTED_LOCATION + import check list
    copyright_text = files["x64-windows/share/simdjson/copyright"].decode("utf-8")
    assert "Zmij:" in copyright_text and "LICENSE-MIT:" in copyright_text
    for name in (
        "bin/simdjson.dll", "lib/simdjson.lib", "share/simdjson/simdjson-config.cmake",
        "share/simdjson/simdjson-config-version.cmake"
    ):
        assert f"x64-windows/{name}" in files
    assert not any(name.startswith("x64-windows/lib/cmake/simdjson") for name in facts["names"])
    assert "x64-windows/bin/spdlog.dll" in files and "x64-windows/bin/fmt.dll" in files
    doctor.verify_offline_snapshot()


def _tiny_snapshot(tmp_path: Path, *, files: dict[str, bytes] | None = None) -> Path:
    """A minimal consistent snapshot: every file listed, the manifest generated from the files."""
    offline = tmp_path / "vcpkg-offline"
    files = files or {
        "THIRD-PARTY-NOTICES.md": b"# notices\n| simdjson | 9.9.9 | MIT | `simdjson-simdjson-v9.9.9.tar.gz` |\n",
        "installed-x64-windows-release.tar.gz": b"old archive",
        "vcpkg-configuration.template.json": b"{}",
        "downloads/simdjson-simdjson-v9.9.9.tar.gz": b"source",
        "downloads/other-v1.0.0.tar.gz": b"other source",
        "overlay-ports/ryml/portfile.cmake": b"port",
        "registry-989f0631.tar.gz": b"registry",
    }
    for rel, data in files.items():
        _write(offline / rel, data)
    (offline / "SHA256SUMS").write_text(
        "".join(f"{_sha256(data)}  {rel}\n" for rel, data in sorted(files.items())), encoding="utf-8", newline="\n"
    )
    return offline


def _plan_for(offline: Path, archive: bytes, *, allowed_added: frozenset[str] = frozenset()):
    """A plan as build_snapshot would return it for this snapshot and the given new archive."""
    archive_path = offline / "installed-x64-windows-release.tar.gz"
    return refresh.SnapshotPlan(
        offline_dir=offline,
        archive_path=archive_path,
        manifest_path=offline / "SHA256SUMS",
        archive_bytes=archive,
        new_sums=refresh.render_sha256sums(offline, {archive_path.name: archive}),
        old_archive=archive_path.read_bytes(),
        old_sums=refresh.read_manifest(offline / "SHA256SUMS"),
        entries=7,
        built={"bin/simdjson.dll": "00" * 32},
        config_files=5,
        allowed_added=allowed_added,
    )


def _snapshot_state(offline: Path) -> dict[str, tuple[bytes, int]]:
    return {
        name: ((offline / name).read_bytes(), (offline / name).stat().st_mtime_ns)
        for name in ("installed-x64-windows-release.tar.gz", "SHA256SUMS")
    }


def _refuse_write(path: Path, data: bytes) -> bool:
    raise AssertionError(f"must not write {path.name}")


def test_refresh_verify_existing_snapshot_follows_doctor_rules(tmp_path, monkeypatch):
    offline = _tiny_snapshot(tmp_path)
    manifest = offline / "SHA256SUMS"
    lines = len(refresh.read_manifest(manifest).splitlines())
    assert refresh.verify_existing_snapshot(offline, manifest) == lines
    monkeypatch.setattr(doctor, "OFFLINE_DIR", offline)
    monkeypatch.setattr(doctor, "SNAPSHOT_MANIFEST", manifest)
    doctor.verify_offline_snapshot()  # doctor agrees on a consistent snapshot

    other = offline / "downloads" / "other-v1.0.0.tar.gz"
    other.write_bytes(b"tampered")
    with pytest.raises(refresh.RefreshError, match="哈希不符: downloads/other-v1.0.0.tar.gz"):
        refresh.verify_existing_snapshot(offline, manifest)
    with pytest.raises(doctor.DoctorError, match="哈希不符"):
        doctor.verify_offline_snapshot()
    other.unlink()
    with pytest.raises(refresh.RefreshError, match="缺失文件: downloads/other-v1.0.0.tar.gz"):
        refresh.verify_existing_snapshot(offline, manifest)
    with pytest.raises(doctor.DoctorError, match="缺失文件"):
        doctor.verify_offline_snapshot()
    _write(other, b"other source")

    # The prebuilt archive is the raw material of the next one: a swapped copy stops the run.
    prebuilt = offline / "installed-x64-windows-release.tar.gz"
    prebuilt.write_bytes(b"swapped")
    with pytest.raises(refresh.RefreshError, match="哈希不符: installed-x64-windows-release.tar.gz"):
        refresh.verify_existing_snapshot(offline, manifest, exempt=frozenset({refresh.NOTICES_NAME}))
    _write(prebuilt, b"old archive")

    # A file dropped into the snapshot rides along into no manifest unless named.
    stray = offline / "downloads" / "stray.tar.gz"
    stray.write_bytes(b"?")
    with pytest.raises(refresh.RefreshError, match="未登记文件: downloads/stray.tar.gz"):
        refresh.verify_existing_snapshot(offline, manifest)
    assert refresh.verify_existing_snapshot(
        offline, manifest, allowed_unlisted=frozenset({"downloads/stray.tar.gz"})
    ) == lines
    stray.unlink()

    # Only the named line is exempt from the hash check: the inventory may be ahead of its line.
    notices = offline / refresh.NOTICES_NAME
    notices.write_bytes(b"# notices, one more row\n")
    with pytest.raises(refresh.RefreshError, match="哈希不符: THIRD-PARTY-NOTICES.md"):
        refresh.verify_existing_snapshot(offline, manifest)
    assert refresh.verify_existing_snapshot(offline, manifest, exempt=frozenset({refresh.NOTICES_NAME})) == lines - 1
    _write(notices, b"# notices\n| simdjson | 9.9.9 | MIT | `simdjson-simdjson-v9.9.9.tar.gz` |\n")

    for line, expected in (
        (f"{'a' * 64}  ../escape\n", "路径逃逸"), ("nonsense\n", "非法行"),
        (f"{_sha256(b'registry')}  registry-989f0631.tar.gz\n", "重复条目")
    ):
        original = manifest.read_bytes()
        manifest.write_bytes(original + line.encode("utf-8"))
        with pytest.raises(refresh.RefreshError, match=expected):
            refresh.verify_existing_snapshot(offline, manifest)
        manifest.write_bytes(original)


@pytest.mark.skipif(os.name != "nt", reason="build_snapshot needs MSVC; only its pre-build gate is exercised here")
def test_refresh_build_snapshot_stops_on_drift_before_building(tmp_path, monkeypatch):
    offline = _tiny_snapshot(tmp_path)
    manifest = offline / "SHA256SUMS"
    vcpkg_json = tmp_path / "vcpkg.json"
    vcpkg_json.write_text(
        json.dumps(
            {
                "name": "auto-qb-cpp",
                "dependencies": ["simdjson"],
                "overrides": [{
                    "name": "simdjson",
                    "version-semver": "9.9.9"
                }]
            }
        ),
        encoding="utf-8"
    )
    # refresh imports doctor under its own name; the module loaded above under an alias is a
    # different object, so the paths have to be redirected on refresh.doctor.
    assert refresh.doctor is not doctor
    for name, value in (
        ("OFFLINE_DIR", offline), ("SNAPSHOT_MANIFEST",
                                   manifest), ("PREBUILT_ARCHIVE", offline / "installed-x64-windows-release.tar.gz"),
        ("REGISTRY_ARCHIVE", offline / "registry-989f0631.tar.gz"), ("VCPKG_JSON", vcpkg_json)
    ):
        monkeypatch.setattr(refresh.doctor, name, value)

    def must_not_build(*args, **kwargs):
        raise AssertionError("the build started although the snapshot on disk is not consistent")

    monkeypatch.setattr(refresh, "load_toolchain", must_not_build)
    args = types.SimpleNamespace(preset="windows-msvc", parallel=2, keep_work=False)
    prebuilt = offline / "installed-x64-windows-release.tar.gz"
    prebuilt.write_bytes(b"swapped")
    with pytest.raises(refresh.RefreshError, match="哈希不符: installed-x64-windows-release.tar.gz"):
        refresh.build_snapshot(args)
    _write(prebuilt, b"old archive")
    _write(offline / "downloads" / "stray.tar.gz", b"?")
    with pytest.raises(refresh.RefreshError, match="未登记文件: downloads/stray.tar.gz"):
        refresh.build_snapshot(args)


def test_refresh_sums_diff_violations_only_allows_owned_lines():
    def sums(**digests: str) -> str:
        return "".join(f"{digest}  {rel}\n" for rel, digest in digests.items())

    archive, notices = "installed-x64-windows-release.tar.gz", "THIRD-PARTY-NOTICES.md"
    owned = frozenset({archive, notices})
    old = sums(
        **{
            archive: _sha256(b"old"),
            notices: _sha256(b"n1"),
            "downloads/src.tar.gz": _sha256(b"src"),
            "downloads/other.tar.gz": _sha256(b"o")
        }
    )

    def gate(new_sums: str, added: frozenset[str] = frozenset()) -> list[str]:
        return refresh.sums_diff_violations(old, new_sums, allowed_changed=owned, allowed_added=added)

    # The archive line and the inventory line may change; nothing else may.
    assert gate(
        sums(
            **{
                archive: _sha256(b"new"),
                notices: _sha256(b"n2"),
                "downloads/src.tar.gz": _sha256(b"src"),
                "downloads/other.tar.gz": _sha256(b"o")
            }
        )
    ) == []
    assert gate(old) == []
    assert gate(
        sums(
            **{
                archive: _sha256(b"old"),
                notices: _sha256(b"n1"),
                "downloads/src.tar.gz": _sha256(b"src"),
                "downloads/other.tar.gz": _sha256(b"changed")
            }
        )
    ) == [f"哈希变化: downloads/other.tar.gz ({_sha256(b'o')[:12]} -> {_sha256(b'changed')[:12]})"]
    assert gate(sums(**{
        archive: _sha256(b"new"),
        notices: _sha256(b"n2"),
        "downloads/src.tar.gz": _sha256(b"src")
    })) == ["缺失条目: downloads/other.tar.gz"]
    extra = sums(
        **{
            archive: _sha256(b"new"),
            notices: _sha256(b"n2"),
            "downloads/src.tar.gz": _sha256(b"src"),
            "downloads/other.tar.gz": _sha256(b"o"),
            "downloads/new.tar.gz": _sha256(b"n")
        }
    )
    # An added line is drift unless it is exactly the file this run is allowed to register.
    assert gate(extra) == ["新增条目: downloads/new.tar.gz"]
    assert gate(extra, frozenset({"downloads/new.tar.gz"})) == []


def test_refresh_conclude_check_consistent_returns_0_and_writes_nothing(tmp_path, capsys):
    offline = _tiny_snapshot(tmp_path)
    plan = _plan_for(offline, b"old archive")  # a faithful rebuild reproduces the archive byte for byte
    before = _snapshot_state(offline)
    assert refresh.conclude(plan, check=True, write=_refuse_write) == 0
    assert _snapshot_state(offline) == before
    assert "[OK] --check: 归档与 SHA256SUMS 均可由本脚本逐字节复现" in capsys.readouterr().out


def test_refresh_conclude_check_inconsistent_returns_1_and_writes_nothing(tmp_path, capsys):
    offline = _tiny_snapshot(tmp_path)
    plan = _plan_for(offline, b"new archive")
    before = _snapshot_state(offline)
    assert refresh.conclude(plan, check=True, write=_refuse_write) == 1
    assert _snapshot_state(offline) == before
    err = capsys.readouterr().err
    assert "[FAIL] --check: 归档不一致" in err and "重跑本脚本" in err

    # The documented flow: the inventory is edited first, --check reports it, nothing is written.
    (offline / refresh.NOTICES_NAME).write_bytes(b"# notices, one more row\n")
    edited = _plan_for(offline, b"old archive")
    before = _snapshot_state(offline)
    assert refresh.conclude(edited, check=True, write=_refuse_write) == 1
    assert "[FAIL] --check: 归档一致、SHA256SUMS不一致" in capsys.readouterr().err
    assert _snapshot_state(offline) == before


def test_refresh_conclude_rewrite_is_idempotent(tmp_path, capsys):
    offline = _tiny_snapshot(tmp_path)
    plan = _plan_for(offline, b"new archive")
    calls = []

    def recording_write(path: Path, data: bytes) -> bool:
        result = refresh._write_if_changed(path, data)
        calls.append((path.name, result))
        return result

    assert refresh.conclude(plan, check=False, write=recording_write) == 0
    assert calls == [("installed-x64-windows-release.tar.gz", True), ("SHA256SUMS", True)]
    assert (offline / "installed-x64-windows-release.tar.gz").read_bytes() == b"new archive"
    assert refresh.read_manifest(offline / "SHA256SUMS") == plan.new_sums
    assert "[OK] 离线快照 SHA256 校验通过 (7 项)" in capsys.readouterr().out

    # Second run with the same products: neither file is touched, both writes report "unchanged".
    calls.clear()
    after_first = _snapshot_state(offline)
    assert refresh.conclude(plan, check=False, write=recording_write) == 0
    assert calls == [("installed-x64-windows-release.tar.gz", False), ("SHA256SUMS", False)]
    assert _snapshot_state(offline) == after_first
    assert "归档无变化、清单无变化" in capsys.readouterr().out
    # And a fresh plan now reproduces what is on disk, so --check agrees.
    assert refresh.conclude(_plan_for(offline, b"new archive"), check=True, write=_refuse_write) == 0


def test_refresh_conclude_refuses_drift_in_both_modes(tmp_path, capsys):
    offline = _tiny_snapshot(tmp_path)
    _plan_for(offline, b"new archive")
    (offline / "downloads" / "other-v1.0.0.tar.gz").write_bytes(b"tampered")  # drifted after the plan
    drifted = _plan_for(offline, b"new archive")
    before = _snapshot_state(offline)
    for check in (True, False):
        assert refresh.conclude(drifted, check=check, write=_refuse_write) == 1
    err = capsys.readouterr().err
    assert err.count("拒绝写回") == 2
    assert "哈希变化: downloads/other-v1.0.0.tar.gz" in err
    assert "重跑" not in err  # never "rerun to fix": a rerun could only launder the drift
    assert _snapshot_state(offline) == before


def test_refresh_conclude_registers_only_the_ports_own_source_archive(tmp_path):
    offline = _tiny_snapshot(tmp_path)
    source_rel = "downloads/simdjson-simdjson-v9.9.9.tar.gz"
    manifest = offline / "SHA256SUMS"
    manifest.write_text(
        "".join(
            line for line in manifest.read_text(encoding="utf-8").splitlines(keepends=True)
            if not line.endswith(f"  {source_rel}\n")
        ),
        encoding="utf-8",
        newline="\n"
    )
    plan = _plan_for(offline, b"new archive")
    assert refresh.conclude(plan, check=False, write=_refuse_write) == 1  # unlisted and not allowed: refused
    plan.allowed_added = frozenset({source_rel})
    assert refresh.conclude(plan, check=False) == 0
    assert refresh.parse_sha256sums(refresh.read_manifest(manifest))[source_rel] == _sha256(b"source")


def test_refresh_main_check_exit_codes_and_idempotent_rewrite(tmp_path, capsys):
    offline = _tiny_snapshot(tmp_path)
    faithful, newer = _plan_for(offline, b"old archive"), _plan_for(offline, b"new archive")
    before = _snapshot_state(offline)
    assert refresh.main(["--check"], build=lambda args: faithful) == 0  # consistent: 0, nothing written
    assert refresh.main(["--check"], build=lambda args: newer) == 1  # inconsistent: 1, still nothing written
    assert _snapshot_state(offline) == before
    assert refresh.main([], build=lambda args: newer) == 0  # write-back
    after_first = _snapshot_state(offline)
    assert after_first != before
    assert refresh.main([], build=lambda args: newer) == 0  # repeated run: no file is touched
    assert _snapshot_state(offline) == after_first
    # A real second run rebuilds its plan against the rewritten files; that plan passes --check.
    assert refresh.main(["--check"], build=lambda args: _plan_for(offline, b"new archive")) == 0
    captured = capsys.readouterr()
    assert captured.err.count("[FAIL] --check") == 1
    assert captured.out.count("[OK] 离线快照已重做: 归档已写入") == 1
    assert captured.out.count("[OK] 离线快照已重做: 归档无变化") == 1


def test_refresh_source_registration_and_pc_version_gates():
    digest = _sha256(b"src")
    assert refresh.source_registration({"downloads/s.tar.gz": digest}, "downloads/s.tar.gz", digest) == "listed"
    assert refresh.source_registration({}, "downloads/s.tar.gz", digest) == "new"
    with pytest.raises(refresh.RefreshError, match="登记值不符"):
        refresh.source_registration({"downloads/s.tar.gz": _sha256(b"replaced")}, "downloads/s.tar.gz", digest)
    refresh.require_pc_version("prefix=${pcfiledir}/../..\r\nVersion: 9.9.9\r\n", "9.9.9")
    refresh.require_pc_version("Version: 9.9.9\n", "9.9.9")
    with pytest.raises(refresh.RefreshError, match="Version"):
        refresh.require_pc_version("Version: 5.5.0\n", "9.9.9")
