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
    seen = []
    seq = [{"search_rev": 1}, {"search_rev": 1}, {"search_rev": 2},
           {"search_rev": 2}, {"search_rev": 3}, {"search_rev": 3}]

    def fake_perf():
        return now["t"]

    def fake_sleep(seconds):
        now["t"] += seconds

    def fake_http_json(url, timeout=10.0, token=""):
        seen.append((url, token))
        return seq[min(len(seen) - 1, len(seq) - 1)]

    monkeypatch.setattr(run_acceptance.time, "perf_counter", fake_perf)
    monkeypatch.setattr(run_acceptance.time, "sleep", fake_sleep)
    monkeypatch.setattr(run_acceptance, "http_json", fake_http_json)
    drift = run_acceptance.measure_tick_drift(
        "http://127.0.0.1:1", "tok", period_s=2.0, duration_s=0.3, poll_interval=0.05)
    # Polling uses /api/status (not the full /api/state body); the caller runs
    # this window after the throughput sample so polling cannot pollute it.
    assert seen and all(url.endswith("/api/status") for url, _ in seen)
    assert all(token == "tok" for _, token in seen)
    assert drift["intervals"] == 2
    assert drift["intervals"] == 2 and drift["max_drift_ms"] == 1900.0
    assert drift["tail_intervals_ms"] == [100.0, 100.0]

    # No search_rev transitions -> intervals 0 and max_drift_ms None (NOT_MEASURED).
    now["t"] = 0.0
    seen.clear()
    monkeypatch.setattr(run_acceptance, "http_json",
                        lambda url, timeout=10.0, token="": {"search_rev": 1})
    quiet = run_acceptance.measure_tick_drift(
        "http://127.0.0.1:1", "tok", period_s=2.0, duration_s=0.2, poll_interval=0.05)
    assert quiet["intervals"] == 0
    assert quiet["max_drift_ms"] is None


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
