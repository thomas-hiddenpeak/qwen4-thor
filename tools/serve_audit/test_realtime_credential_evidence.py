"""Replay redacted native credential evidence and reject inconsistent grant or audio records."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_audit.realtime_credential_evidence import LEAD, check_exchanges
from tools.serve_audit.sdk_business_evidence import Catalog, CLIENTS
from tools.serve_live.client_acceptance import phone_query_matches


class RealtimeCredentialEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(__file__).resolve().parents[2] / "docs/evidence/serve-realtime-credential-contract-20261130"
        raw = (directory / "candidate-wire.json").read_bytes()
        cls.proof = json.loads((directory / "candidate.json").read_bytes())
        if hashlib.sha256(raw).hexdigest() != cls.proof["wire_sha256"]:
            raise ValueError("Candidate wire evidence changed")
        cls.wire = json.loads(raw)
        cls.catalog = Catalog.published()

    def check(self, wire):
        return check_exchanges(wire["issued"], wire["redeemed"], CLIENTS, self.proof["issuers"],
                               self.proof["source_audio"], self.proof["translation_audio"], self.catalog,
                               phone_query_matches)

    def test_distinct_grants_and_complete_business_exchanges(self):
        rows = self.check(self.wire)
        self.assertEqual(len(rows), 24)
        self.assertEqual({sdk for sdk, _ in rows}, set(CLIENTS))
        self.assertEqual(self.proof["grant_requests"], self.proof["discrete_websockets"])
        self.assertEqual(self.proof["grant_requests"] + self.proof["corroborating_http"], 28)
        self.assertEqual(self.proof["guard"]["status"], "COMPLETED")
        self.assertTrue(self.proof["guard"]["released"])
        self.assertEqual(self.proof["independent_chat"], "42")

    def test_mismatched_grant_or_client(self):
        for part, field, wrong in (("redeemed", "secret_sha256", "0" * 64),
                                   ("issued", "role", "another client"),
                                   ("issued", "accessor", "generic")):
            with self.subTest(part=part, field=field):
                wire = deepcopy(self.wire)
                wire[part][LEAD]["standard"][field] = wrong
                with self.assertRaises(ValueError):
                    self.check(wire)

    def test_mismatched_speech(self):
        for kind, field, wrong in (("transcription", "clip_sha256", "f" * 64),
                                   ("translation", "spoken", "Today's weather is warm."),
                                   ("translation", "pcm_bytes", 0)):
            with self.subTest(kind=kind, field=field):
                wire = deepcopy(self.wire)
                wire["redeemed"][LEAD][kind][field] = wrong
                with self.assertRaises(ValueError):
                    self.check(wire)

    def test_repeated_session_and_wrong_transcription_shape(self):
        wire = deepcopy(self.wire)
        row = wire["redeemed"][LEAD]
        row["translation"]["session"] = row["legacy"]["session"]
        with self.assertRaises(ValueError):
            self.check(wire)
        wire = deepcopy(self.wire)
        grant = wire["issued"][LEAD]["transcription"]
        for value in (grant["parsed"], grant["wire"]["reply"]):
            value["input_audio_transcription"]["languages"] = []
        with self.assertRaises(ValueError):
            self.check(wire)


if __name__ == "__main__":
    unittest.main()
