"""Regression controls for read-only capacity comparisons."""
import copy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.ci import release_capacity as checks


def pin(value):
    return sha256(value.encode()).hexdigest()


def write(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    raw = json.dumps(data).encode()
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


class CapacityReuse(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        self.previous = base / "issued.json"
        self.packages = base / "registration/packages.json"
        self.candidate = base / "candidate.json"
        self.data = {}
        self.old = {key: self.make_payload(key) for key in checks.ROLES}
        self.issued = dict(status="PASS", publication=dict(
            status="PASS", publication_revision=2, engine=self.old["primary"]["binary"],
            **{k: row["manifest_sha256"] for k, row in self.old.items()}),
            qualification=dict(packages_sha256=write(self.packages, self.old)))
        self.digest = write(self.previous, self.issued)
        self.new = {key: self.make_payload(key, self.old[key]) for key in checks.ROLES}
        mock = patch.object(checks, "load", side_effect=lambda row: self.data[row["manifest_sha256"]])
        mock.start()
        self.addCleanup(mock.stop)

    def make_payload(self, role, parent=None):
        label = ("new-" if parent else "old-") + role
        binary, protocol = pin(role), pin(role + "-protocol")
        profiles = {k: pin(role + k) for k in checks.profile_contract.NAMES}
        clients = {"stream.py": pin(label)}
        core = dict(files={"q4t": binary, "acceptance.json": pin(label + "-decision"),
                           "q4t.release.json": pin(label + "-release"), "source/runtime.py": pin(role)},
                    protocol_sha256=protocol, settings={"mtp": True, "limit": 64},
                    response_sdk_readers=clients)
        files = {"bin/q4t-ingress": pin("ingress"), "bin/q4t-guardian": pin(label),
                 "native-build.json": pin(label), "source/tools/serve_recovery/host_entry.py": pin(label),
                 "source/tools/serve_recovery/outer_store.py": pin(role),
                 **{f"profile-{k}.json": v for k, v in profiles.items()}}
        outer = dict(files=files, engine_manifest_sha256=pin("engine" + label),
                     model_assets=[pin(role)], recovery_profile_policy=dict(enabled=True),
                     recovery_profiles=dict(qualifications={
                         k: dict(evidence_sha256=v) for k, v in profiles.items()}))
        native = {"src/service/guardian_main.cpp": pin(label), "src/common.cpp": pin("common")}
        release = dict(source_commit=pin(role), acceptance_decision_sha256=core["files"]["acceptance.json"],
                       observed_configuration=dict(memory_admission=100),
                       release_declarations=dict(profile=checks.package.APPLICATION_DECLARATION_PROFILE,
                                                 directory=label),
                       chat_protocol=dict(config_schema=label, config_schema_sha256=pin("config")))
        accepted = dict(client_files=clients, capacity_qualification=pin("observed" + role),
                        business=pin("business" + role), default_business=pin("http" + role))
        row = dict(role=role, package=label, binary=binary, native_source=pin(role),
                   protocol=protocol, manifest_sha256=pin(label), ingress_sha256=files["bin/q4t-ingress"],
                   native_build_sha256=files["native-build.json"], engine_manifest_sha256=pin("engine" + label),
                   profile_sha256=profiles, capacity_qualification=accepted["capacity_qualification"],
                   client_files=clients, shell={"source_manifest_sha256": pin("inputs")})
        if parent:
            row["parent"] = parent["manifest_sha256"]
            previous = self.data[row["parent"]].engine
            release["inherited_release"] = {"sha256": previous["files"]["q4t.release.json"]}
            accepted["inherited_capacity"] = dict(issued=self.digest, package=row["parent"],
                decision=previous["files"]["acceptance.json"], profiles=profiles)
        self.data[pin(label)] = checks.Sealed(outer, core, clients, native, accepted, release)
        return row

    def check(self):
        return checks.compare(self.previous, self.digest, self.candidate, write(self.candidate, self.new))

    def test_two_roles_keep_separate_business_gate(self):
        result = self.check()
        self.assertTrue(result["capacity_inputs_matched"])
        self.assertTrue(result["service_acceptance_required"])
        self.assertEqual(result["model_starts"], 0)
        for role, report in result["roles"].items():
            self.assertEqual(report["changed_clients"], ["stream.py"])
            self.assertEqual(report["profiles"], self.old[role]["profile_sha256"])

    def test_wrong_pinned_receipts(self):
        candidate = write(self.candidate, self.new)
        for p in (self.previous, self.packages, self.candidate):
            with self.subTest(path=p):
                raw = p.read_bytes()
                p.write_bytes(raw + b" ")
                with self.assertRaisesRegex(ValueError, "expected digest"):
                    checks.compare(self.previous, self.digest, self.candidate, candidate)
                p.write_bytes(raw)

    def test_parent_binding_and_role_swap(self):
        for role in checks.ROLES:
            for field in ("role", "parent", "protocol", "engine_manifest_sha256", "binary",
                          "capacity_qualification", "native_source", "profile_sha256"):
                with self.subTest(role=role, field=field):
                    peer = "fallback" if role == "primary" else "primary"
                    with patch.dict(self.new[role], {field: self.new[peer][field]}):
                        with self.assertRaises(ValueError):
                            self.check()

    def test_equal_bytes_of_one_component_do_not_cover_other_changes(self):
        for role in checks.ROLES:
            tag = self.new[role]["manifest_sha256"]
            for path, value in (
                    ("engine.settings.mtp", 1), ("engine.settings.limit", 128),
                    ("engine.files/source/runtime.py", pin("scheduler")),
                    ("manifest.model_assets", []), ("manifest.recovery_profile_policy", {}),
                    ("manifest.files/bin/q4t-ingress", pin("gateway")),
                    ("manifest.files/profile-light.json", pin("light")),
                    ("manifest.files/source/tools/serve_recovery/outer_store.py", pin("other")),
                    ("native/src/common.cpp", pin("shared")),
                    ("native/src/service/guardian_main.cpp", pin("old-" + role)),
                    ("release.observed_configuration.memory_admission", 99),
                    ("release.chat_protocol.config_schema_sha256", pin("schema")),
                    ("release.inherited_release.sha256", pin("release")),
                    ("acceptance.inherited_capacity.decision", pin("decision")),
                    ("acceptance.inherited_capacity.issued", pin("other")),
                    ("acceptance.business", pin("new")),
                    ("clients/extra.py", pin("extra"))):
                with self.subTest(role=role, path=path):
                    payload = copy.deepcopy(self.data[tag])
                    prefix, sep, suffix = path.partition("/")
                    parts = prefix.split(".") + ([suffix] if sep else [])
                    row = vars(payload)
                    for name in parts[:-1]:
                        row = row[name]
                    row[parts[-1]] = value
                    with patch.dict(self.data, {tag: payload}), self.assertRaises(ValueError):
                        self.check()

    def test_missing_or_additional_role(self):
        with patch.dict(self.new, {"spare": self.old["primary"]}):
            with self.assertRaises(ValueError):
                self.check()
        del self.new["fallback"]
        with self.assertRaises(ValueError):
            self.check()

    def test_duplicate_input_keys_and_symlink(self):
        raw = '{"status": 1, "status": 2}'
        self.candidate.write_text(raw)
        with self.assertRaisesRegex(RuntimeError, "duplicate metadata"):
            checks.pinned_json(self.candidate, pin(raw))
        self.candidate.unlink()
        self.candidate.symlink_to(self.previous)
        with self.assertRaisesRegex(RuntimeError, "regular file"):
            checks.pinned_json(self.candidate, self.digest)


if __name__ == "__main__":
    unittest.main()
