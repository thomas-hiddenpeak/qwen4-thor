"""Restore the measured capacities and reject a changed WebSocket observation."""
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] / "docs/evidence" /
            "serve-responses-websocket-20261211/profile-observations.json")


class ResponsesWebSocketQualification(unittest.TestCase):
    def test_independent_packages_and_capacities(self):
        snapshots = json.loads(EVIDENCE.read_bytes())
        for role, fmt, receipt in (
            ("candidate", live.RESPONSES_WEBSOCKET_PRIMARY_RECORD,
             live.RESPONSES_WEBSOCKET_PRIMARY_RECEIPT),
            ("retained", live.RESPONSES_WEBSOCKET_RETAINED_RECORD,
             live.RESPONSES_WEBSOCKET_RETAINED_RECEIPT),
        ):
            snapshot = snapshots[role]
            for profile in ("primary", "light"):
                with self.subTest(role=role, profile=profile):
                    observed = snapshot["roles"][profile]
                    proof = dict(observation=observed, acceptance_sha256=snapshot["acceptance_sha256"],
                                 evidence_sha256={receipt: snapshot["witnesses"][profile]})
                    row = dict(format=fmt, profile=profile, business={"live": proof},
                               identity=dict(binary_sha256=observed["engine"],
                                             protocol_sha256=observed["protocol"]),
                               environment=dict(lease_result_sha256=observed["lease_sha256"]))
                    self.assertEqual(live.responses_websocket_witness(row), observed)
                    with self.assertRaises(ValueError):
                        live.responses_websocket_witness(dict(row, profile="light" if
                                                              profile == "primary" else "primary"))
                    changed = dict(observed, customer=dict(observed["customer"], answer="unknown"))
                    proof.update(observation=changed, evidence_sha256={receipt: ledger.digest(changed)})
                    with self.assertRaises(ValueError):
                        live.responses_websocket_witness(row)
