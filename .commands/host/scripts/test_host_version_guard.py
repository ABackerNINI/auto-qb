"""宿主转发版本单一权威同步守卫: 派生关系 / schema 与运行时绑定 / source_digest 读取校验。

覆盖 version-unify(daemon 自包含改造计划期一地基): host_protocol 的 HostVersion 契约是
6 套版本标识的单一权威源; host_install 的 MANIFEST_SCHEMA/PAYLOAD_SCHEMA/version.json
schema/task_signature 都由该契约派生, 不再独立硬编码; read_version_marker 读取时校验
source_digest 与 files 清单一致, 篡改即 fail-fast 拒绝。

测试纪律: 全部使用临时目录, 不触碰真实 %LOCALAPPDATA%\\commands-host, 不调用 schtasks/UAC。

## 测试计划
- test_version_contract_derives_all_schemas                  契约派生: 改协议版本权威源后 manifest/payload/marker schema 一致跟随
- test_source_manifest_fields_bind_to_contract               运行时清单绑定: build_source_manifest 的 schema/版本/协议/digest 全来自权威契约
- test_marker_schema_signature_and_digest_bind_to_contract    version.json 写入绑定: schema/task_signature/source_digest 来自权威契约与清单; 签名经真实 _task_definition 取权威方法(红→绿证明绑定)
- test_read_version_marker_rejects_tampered_source_digest     digest 完整性: 篡改 marker 的 source_digest 或 files 均被 read_version_marker 拒绝
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_install as hi  # noqa: E402
import host_protocol as proto  # noqa: E402


def _spec_without_signature() -> dict:
    """模拟 _task_definition 签名前的 spec(7 字段, 与 _write_marker 的 task 子对象同形)。"""
    return {
        "name": proto.SCHEDULED_TASK_NAME,
        "user": "DOM\\user",
        "command": r"C:\Python\pythonw.exe",
        "arguments": r"C:\rt\host_daemon.py --data-dir C:\data",
        "script": r"C:\rt\host_daemon.py",
        "data_dir": r"C:\data",
        "working_dir": r"C:\rt",
    }


def _write_raw_marker(root: Path, source_manifest: dict, spec: dict, signature: str) -> dict:
    hi._write_marker(
        root, source_manifest, spec,
        now="2026-12-20T00:00:00+08:00", installed_at="2026-12-20T00:00:00+08:00",
        data_dir=root, task_signature=signature,
    )
    return json.loads((root / hi.VERSION_FILENAME).read_text(encoding="utf-8"))


class VersionContractTest(unittest.TestCase):
    def test_version_contract_derives_all_schemas(self):
        # 对外符号保留原值语义
        self.assertEqual(proto.PROTOCOL_VERSION, 1)
        self.assertEqual(proto.RUNTIME_VERSION, "1.0.0")
        self.assertEqual(hi.MANIFEST_SCHEMA, 1)
        self.assertEqual(hi.PAYLOAD_SCHEMA, 1)

        # host_install 的 schema 常量由契约派生, 不再独立硬编码
        self.assertEqual(hi.MANIFEST_SCHEMA, proto.HOST_VERSION.manifest_schema)
        self.assertEqual(hi.MANIFEST_SCHEMA, proto.HOST_VERSION.marker_schema)
        self.assertEqual(hi.PAYLOAD_SCHEMA, proto.HOST_VERSION.payload_schema)
        self.assertEqual(proto.HOST_VERSION.manifest_schema, proto.PROTOCOL_VERSION)

        # 改权威源(协议版本)后, 三个派生 schema 必须一致跟随
        changed = replace(proto.HOST_VERSION, protocol_version=7, runtime_version="7.0.0")
        self.assertEqual(changed.manifest_schema, 7)
        self.assertEqual(changed.payload_schema, 7)
        self.assertEqual(changed.marker_schema, 7)
        self.assertEqual(changed.runtime_version, "7.0.0")

    def test_source_manifest_fields_bind_to_contract(self):
        manifest = hi.build_source_manifest()
        self.assertEqual(manifest["schema"], hi.MANIFEST_SCHEMA)
        self.assertEqual(manifest["schema"], proto.HOST_VERSION.marker_schema)
        self.assertEqual(manifest["runtime_version"], proto.RUNTIME_VERSION)
        self.assertEqual(manifest["protocol_version"], proto.PROTOCOL_VERSION)
        self.assertEqual(manifest["digest"], hi._manifest_digest(manifest["files"]))

    def test_marker_schema_signature_and_digest_bind_to_contract(self):
        # 签名必须走真实生产路径 _task_definition -> HOST_VERSION.task_signature,
        # 不在测试里自算 signature 再喂 _write_marker(那样无法证明绑定关系)。
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"

            # 红→绿绑定证明: 桩掉权威方法, 真实 _task_definition 必须调用它并采用返回值。
            # 修复前 _task_definition 内联 sha256 -> 此桩不被调用、断言失败(红);
            # 修复后调用权威方法 -> 签名等于桩返回值(绿)。
            sentinel = "d" * 64
            seen: list[dict] = []

            def _fake_signature(task_spec):
                seen.append(dict(task_spec))
                return sentinel

            with mock.patch.object(proto.HostVersion, "task_signature", staticmethod(_fake_signature)):
                bound_spec = hi._task_definition(root, data_dir)
            self.assertEqual(bound_spec["signature"], sentinel)
            self.assertEqual(len(seen), 1, "_task_definition 必须通过 HOST_VERSION.task_signature 取签名")
            self.assertNotIn("signature", seen[0], "传给权威方法的应是签名前的任务字段集")
            self.assertEqual(seen[0]["name"], proto.SCHEDULED_TASK_NAME)

            # 取值语义不变: 真实 spec 的签名与权威算法、改动前内联 sha256 逐字节一致
            spec = hi._task_definition(root, data_dir)
            task_fields = {k: v for k, v in spec.items() if k != "signature"}
            canonical = json.dumps(task_fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            self.assertEqual(spec["signature"], proto.HOST_VERSION.task_signature(task_fields))
            self.assertEqual(spec["signature"], hashlib.sha256(canonical.encode("utf-8")).hexdigest())

            # marker 的 task_signature 取自上面的真实 spec, 而非测试自算
            files = {"host_daemon.py": {"sha256": "b" * 64, "size": 3}}
            manifest = {"digest": hi._manifest_digest(files), "files": files}
            raw = _write_raw_marker(root, manifest, spec, spec["signature"])
            self.assertEqual(raw["schema"], hi.MANIFEST_SCHEMA)
            self.assertEqual(raw["schema"], proto.PROTOCOL_VERSION)
            self.assertEqual(raw["runtime_version"], proto.RUNTIME_VERSION)
            self.assertEqual(raw["protocol_version"], proto.PROTOCOL_VERSION)
            self.assertEqual(raw["source_digest"], manifest["digest"])
            self.assertEqual(raw["task_signature"], spec["signature"])

            # 合法 marker 可读, 且字段已归一化
            marker = hi.read_version_marker(root)
            self.assertEqual(marker["source_digest"], manifest["digest"])
            self.assertEqual(marker["files"], manifest["files"])

    def test_read_version_marker_rejects_tampered_source_digest(self):
        spec = _spec_without_signature()
        signature = proto.HOST_VERSION.task_signature(spec)
        files = {"host_daemon.py": {"sha256": "b" * 64, "size": 3}}
        manifest = {"digest": hi._manifest_digest(files), "files": files}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = _write_raw_marker(root, manifest, spec, signature)
            self.assertIsNotNone(hi.read_version_marker(root))

            # 篡改 1: 只改 source_digest -> 读取即拒
            tampered = dict(good)
            tampered["source_digest"] = "f" * 64
            hi.host_state.atomic_write_json(hi.version_path(root), tampered)
            with self.assertRaises(hi.InstallError) as ctx:
                hi.read_version_marker(root)
            self.assertEqual(ctx.exception.code, "corrupt_install")

            # 篡改 2: 只改 files 里的 sha256, 保留旧 digest -> 同样被拒
            tampered = dict(good)
            tampered["files"] = {"host_daemon.py": {"sha256": "c" * 64, "size": 3}}
            hi.host_state.atomic_write_json(hi.version_path(root), tampered)
            with self.assertRaises(hi.InstallError) as ctx:
                hi.read_version_marker(root)
            self.assertEqual(ctx.exception.code, "corrupt_install")

            # 篡改 3: 缺失 source_digest -> 读取即拒
            tampered = dict(good)
            tampered.pop("source_digest")
            hi.host_state.atomic_write_json(hi.version_path(root), tampered)
            with self.assertRaises(hi.InstallError) as ctx:
                hi.read_version_marker(root)
            self.assertEqual(ctx.exception.code, "corrupt_install")


if __name__ == "__main__":
    unittest.main()
