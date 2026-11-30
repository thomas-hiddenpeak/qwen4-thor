"""Distinguish a valid issued SDK method from controls, a stale release, or a forged accessor."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools.serve_audit.issued_realtime_credentials import credential_campaign
from tools.serve_audit.sdk_business_evidence import Catalog, CLIENTS


class IssuedRealtimeCredentialTests(unittest.TestCase):
    source = Path(__file__).resolve().parents[2] / "docs/evidence/serve-realtime-credential-contract-20261130"

    def test_frozen_clients_redeemed_all_four_credential_types(self):
        name, rows, statuses, source = credential_campaign(self.source, CLIENTS, Catalog.published())
        self.assertEqual(name, "realtime-credential-issuance")
        self.assertEqual(statuses, {"200":24})
        self.assertEqual(len({(sdk,row["path"]) for sdk,row in rows}), 24)
        self.assertEqual(source["sdk_accessors"], {"resource":21, "generic":3})
        self.assertEqual((source["separate_http_controls"],source["separate_websockets"]), (4,24))

    def test_rejects_another_package_and_a_false_typed_method(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / self.source.name
            folder.mkdir()
            for name in ("delivery.json","candidate.json","candidate-wire.json","capacity.json","managed.json"):
                (folder/name).write_bytes((self.source/name).read_bytes())
            metadata = json.loads((folder/"delivery.json").read_bytes())
            foreign = deepcopy(metadata)
            foreign["publication"]["fallback"] = "7"*64
            (folder/"delivery.json").write_text(json.dumps(foreign))
            with self.assertRaises(ValueError):
                credential_campaign(folder, CLIENTS, Catalog.published())
            wire = json.loads((folder/"candidate-wire.json").read_bytes())
            wire["issued"]["python-2.8.1"]["translation"]["accessor"] = "resource"
            raw = json.dumps(wire).encode()
            (folder/"candidate-wire.json").write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            metadata["evidence_sha256"]["candidate-wire.json"] = digest
            proof = json.loads((folder/"candidate.json").read_bytes())
            proof["wire_sha256"] = digest
            raw = json.dumps(proof).encode()
            (folder/"candidate.json").write_bytes(raw)
            metadata["evidence_sha256"]["candidate.json"] = hashlib.sha256(raw).hexdigest()
            (folder/"delivery.json").write_text(json.dumps(metadata))
            with self.assertRaises(ValueError):
                credential_campaign(folder, CLIENTS, Catalog.published())


if __name__ == "__main__":
    unittest.main()
