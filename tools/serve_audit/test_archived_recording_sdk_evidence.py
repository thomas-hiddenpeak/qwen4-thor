"""Exercise the two real capacity runs and counterexamples to their attribution."""

from copy import deepcopy
import csv
import json
import unittest

from tools.serve_audit import archived_recording_sdk_evidence as recording
from tools.serve_audit.sdk_business_evidence import Catalog, CLIENTS, EVIDENCE


class ArchivedRecordingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog.published()
        directory = EVIDENCE / recording.MATRIX
        paths = (EVIDENCE / recording.ORIGINAL, directory / "recording-device.json",
                 directory / "delivery.json", directory / "recording-sdk-binding.json")
        cls.inputs = [json.loads(path.read_bytes()) for path in paths]
        with (directory / "methods.csv").open(newline="") as table:
            cls.modes, = (r for r in csv.DictReader(table) if (r["method"], r["path"]) == recording.OPERATION)

    def test_two_distinct_responses_for_each_sdk(self):
        _, packets, codes, source = recording.recording_campaign(EVIDENCE, CLIENTS, self.catalog)
        self.assertEqual((codes, source["revision"], len(packets)), ({"200": 12}, 574, 12))
        for sdk in CLIENTS:
            own = [p for client, p in packets if client == sdk]
            self.assertEqual(len({p["trace"] for p in own}), 2)
            for p in own:
                self.assertEqual(self.catalog.match(p, client=sdk), recording.OPERATION)
                self.assertEqual("query" in p, sdk.startswith("node-"))

    def test_changed_identity_or_unobserved_success_is_rejected(self):
        def response(record):
            return record[1]["profiles"]["light"]["sdk"][0]

        for name, change in (
            ("other session", lambda r: r[3].update(session_id="live_" + "1"*32)),
            ("different WAV", lambda r: response(r).update(sha256="0"*64)),
            ("different accessor", lambda r: response(r).update(mode="resource")),
            ("duplicate response", lambda r: r[1]["profiles"]["light"].update(sdk=r[1]["profiles"]["primary"]["sdk"])),
            ("unissued engine", lambda r: r[2]["packages"]["fallback"].update(engine="0"*64)),
            ("wrong MTP mode", lambda r: r[1]["profiles"]["light"]["actual_configuration"].update(mtp_enabled=True)),
            ("foreign access", lambda r: r[1]["profiles"]["primary"].update(foreign_download=200)),
            ("extra control", lambda r: r[1]["final"].update(signed_downloads=13)),
            ("corrupt response file", lambda r: r[3]["requests"]["light"][0].update(source_sha256="0"*64)),
        ):
            with self.subTest(name=name):
                inputs = deepcopy(self.inputs)
                change(inputs)
                with self.assertRaises(ValueError):
                    recording.downloads(*inputs, self.modes, CLIENTS, self.catalog)
