"""A stopped receipt must agree with the current local service, even after a switch."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.serve_audit import refresh_release_handoff as handoff


class StoppedHandoffTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.build = self.root / "build"
        self.state = self.build / "service-native-state"
        self.status = self.root / "docs/STATUS.md"
        self.status.parent.mkdir()
        self.status.write_text("## 当前实际默认\n\nold\n\n## 全部任务进展与剩余缺口\n\n| Q02/Q03 | old |\n")
        self.tasks = self.status.with_name("serve-master-goals-v2.json")
        self.tasks.write_text(json.dumps({"tasks": [{"id": "Q02"}]}))
        self.file = self.status.with_name("issued.json")
        self.before = self.status.read_bytes(), self.tasks.read_bytes()

        def install(name, data):
            path = self.build / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return hashlib.sha256(data).hexdigest()

        primary = install("service/manifest.json", b"primary")
        fallback = hashlib.sha256(b"fallback").hexdigest()
        engine = install("q4t", b"binary")
        self.pub = dict(status="PASS", desired="STOPPED", model_starts=0, protected_files=13,
                        profile_budget_preserved=True, primary=primary, fallback=fallback,
                        engine=engine, publication_revision=14, profile_revision=5,
                        version_revision=8)
        self.service = dict(service_id="abc", manifest_sha256=primary, package=str(self.build / "service"))
        self.run = dict(service_id="abc", desired="STOPPED",
                        active=dict(model=None, gateway=None, controller=None))
        self.current = dict(package=self.service["package"], manifest_sha256=primary,
                            engine_binary_sha256=engine,
                            engine_release_sha256=install("q4t.release.json", b"metadata"),
                            service_release_sha256=install("service.release.json", b"service"))
        self.version = dict(revision=8, selected="primary", switch=None, terminal_fault=None,
                            registry=dict(root_manifest_sha256=primary, payloads=dict(
                                primary=dict(manifest_sha256=primary),
                                fallback=dict(manifest_sha256=fallback))))
        self.profile = dict(revision=5, pending=None)
        self.store()

    def store(self):
        self.file.write_text(json.dumps(dict(stage="issued", publication=self.pub,
                                              required_methods=20, declared_methods=15)))
        self.state.mkdir(exist_ok=True)
        (self.state / "ledger.json").write_text(json.dumps(dict(state=self.run)))
        (self.state / "service.json").write_text(json.dumps(self.service))
        for name, value in (("service-publication", dict(phase="stable", revision=14, current=self.current)),
                            ("version-selection", self.version), ("profile-selection", self.profile)):
            folder = self.state / name
            folder.mkdir(exist_ok=True)
            (folder / "policy.json").write_text(json.dumps(dict(state=dict(policy=value))))

    def refresh(self):
        handoff.refresh(self.root, self.root, self.file)

    def reject(self):
        with self.assertRaises(ValueError):
            self.refresh()
        self.assertEqual((self.status.read_bytes(), self.tasks.read_bytes()), self.before)

    def test_stopped_and_stable(self):
        self.refresh()
        self.assertIn("默认 rev14", self.status.read_text())
        current = json.loads(self.tasks.read_bytes())["tasks"][0]["latest_release"]
        self.assertEqual(current["revision"], 14)

    def test_restarted_after_publication(self):
        self.run["desired"] = "RUNNING"
        self.store()
        self.reject()

    def test_history_must_not_shadow_live_reader_or_change_handoff(self):
        self.status.write_text("历史默认 rev12\n" + self.status.read_text())
        self.before = self.status.read_bytes(), self.tasks.read_bytes()
        self.reject()

    def test_history_after_handoff_is_preserved(self):
        self.status.write_text(self.status.read_text() + "\n历史默认 rev12\n")
        self.refresh()
        text = self.status.read_text()
        self.assertLess(text.index("默认 rev14"), text.index("历史默认 rev12"))
        self.assertTrue(text.endswith("历史默认 rev12\n"))

    def test_registration_only_observer_can_track_a_running_service(self):
        self.run["desired"] = "RUNNING"
        self.run["active"]["model"] = {"pid": 1234}
        self.store()
        handoff.verify_registration(self.build, self.pub)
        self.assertEqual((self.status.read_bytes(), self.tasks.read_bytes()), self.before)

    def test_stop_still_draining(self):
        for role in self.run["active"]:
            with self.subTest(role=role), patch.dict(self.run["active"], {role: {"pid": 7}}):
                self.store()
                self.reject()

    def test_current_service_and_role_heads_must_match(self):
        changes = ((self.run, "service_id", "old"), (self.run, "active", {}),
                   (self.run["active"], "model", False),
                   (self.service, "manifest_sha256", self.pub["fallback"]),
                   (self.service, "package", "/stale"), (self.current, "package", "/stale"),
                   (self.current, "engine_binary_sha256", self.pub["primary"]),
                   (self.version, "selected", "fallback"), (self.version, "switch", {}),
                   (self.version, "revision", 9), (self.version, "terminal_fault", "exhausted"),
                   (self.version["registry"], "root_manifest_sha256", self.pub["fallback"]),
                   (self.profile, "revision", 6), (self.profile, "pending", {}),
                   (self.pub, "version_revision", 8.0), (self.pub, "profile_revision", 5.0))
        for item, key, value in changes:
            with self.subTest(key=key, value=value), patch.dict(item, {key: value}):
                self.store()
                self.reject()

    def test_stale_release_files(self):
        for name in ("service.release.json", "q4t.release.json"):
            with self.subTest(name=name):
                path = self.build / name
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                self.reject()
                path.write_bytes(original)

    def test_omitted_revisions_cannot_force_legacy_check(self):
        del self.pub["profile_revision"]
        del self.pub["version_revision"]
        self.store()
        self.reject()

    def test_missing_live_heads(self):
        for name in ("ledger.json", "service.json", "profile-selection/policy.json"):
            with self.subTest(name=name):
                (self.state / name).unlink()
                self.reject()
                self.store()

    def test_restart_while_computing_handoff(self):
        original = handoff.refresh_queue

        def start(*args):
            original(*args)
            self.run["desired"] = "RUNNING"
            self.store()

        with patch.object(handoff, "refresh_queue", start):
            self.reject()


if __name__ == "__main__":
    unittest.main()
