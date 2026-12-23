"""Verify a candidate transcription handoff against the genuine delegated project recording."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from tools.serve_audit import realtime_transcription_handoff as handoff
from tools.serve_audit.realtime_credential_evidence import LEAD
from tools.serve_audit.sdk_business_evidence import Catalog


class TranscriptionHandoffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        evidence = Path(__file__).resolve().parents[2] / "docs/evidence/serve-realtime-credential-contract-20261130"
        cls.capacity_receipt = evidence / "capacity.json"
        proof = json.loads((evidence / "candidate.json").read_bytes())
        wire = json.loads((evidence / "candidate-wire.json").read_bytes())
        cls.role = proof["issuers"][LEAD]
        grant = wire["issued"][LEAD]["transcription"]
        # The candidate's ordinary-API negative control used the standard grant.
        # Use its response shape as a fixture for the credential-specific digest.
        cls.record = dict(role=cls.role, sdk=LEAD, grant=grant,
                          socket=wire["redeemed"][LEAD]["transcription"],
                          ordinary_api=dict(wire["side_traffic"]["ordinary_scope_checks"][0],
                                            sha256=grant["secret_sha256"]))
        cls.clip = proof["source_audio"]
        cls.catalog = Catalog.published()

    def check(self, record, previous=None):
        handoff.verify(record, self.role, self.clip, self.catalog, previous)

    def test_project_audio_and_http_credential(self):
        self.check(self.record)
        self.assertEqual(self.record["socket"]["clip_sha256"], self.clip["sha256"])

    def test_recorded_primary_and_light_delegations_are_independent(self):
        roles = json.loads(self.capacity_receipt.read_bytes())["roles"]
        primary, light = (roles[name]["sdk"] for name in ("primary", "light"))
        handoff.verify(primary, "alpha", self.clip, self.catalog)
        handoff.verify(light, "beta", self.clip, self.catalog, primary)
        exchanged = dict(light, socket=primary["socket"])
        with self.assertRaises(ValueError):
            handoff.verify(exchanged, "beta", self.clip, self.catalog, primary)

    def test_reject_wrong_owner_audio_and_http_scope(self):
        for part, key, value in (("socket", "clip_sha256", "a" * 64),
                                 ("ordinary_api", "path", "/v1/respond"),
                                 ("ordinary_api", "status", 200),
                                 ("ordinary_api", "sha256", "d" * 64),
                                 ("ordinary_api", "trace", self.record["grant"]["wire"]["trace"]),
                                 ("grant", "role", "third-tenant")):
            with self.subTest(part=part, key=key):
                record = deepcopy(self.record)
                record[part][key] = value
                with self.assertRaises(ValueError):
                    self.check(record)
        with self.assertRaises(ValueError):
            self.check(self.record, self.record)

    def test_old_ticket_must_still_be_unexpired_at_rejection(self):
        before = deepcopy(self.record)
        before["grant"]["secret_sha256"] = "b" * 64
        before["grant"]["wire"]["trace"] = "req-" + "a" * 32
        before["socket"]["session"] = "previous-socket"
        expiry = before["grant"]["wire"]["reply"]["client_secret"]["expires_at"]
        now = deepcopy(self.record)
        now["superseded"] = dict(path=handoff.SOCKET_PATH, status=401, code="invalid_api_key",
                                 trace="req-" + "b" * 32, sha256="b" * 64,
                                 expires_at=expiry, checked_at=expiry - 1)
        self.check(now, before)
        for key, value in (("checked_at", expiry), ("sha256", "f" * 64), ("status", 403),
                           ("path", "/v1/models"), ("trace", self.record["ordinary_api"]["trace"])):
            with self.subTest(key=key):
                changed = deepcopy(now)
                changed["superseded"][key] = value
                with self.assertRaises(ValueError):
                    self.check(changed, before)


if __name__ == "__main__":
    unittest.main()
