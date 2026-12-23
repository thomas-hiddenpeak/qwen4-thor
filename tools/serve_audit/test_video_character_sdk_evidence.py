"""Verify genuine registered video assets, six SDK transports and a tenant-scoped model tool."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from tools.serve_audit.sdk_business_evidence import Catalog, CLIENTS
from tools.serve_audit.video_character_business import check_actor
from tools.serve_audit.video_character_sdk_evidence import tool_packets, video_character_campaign


class VideoCharacterEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(__file__).resolve().parents[2] / "docs/evidence/serve-video-character-sdk-20261201"
        cls.wire = json.loads((cls.dir / "sdk-wire.json").read_bytes())
        cls.proof = json.loads((cls.dir / "issued.json").read_bytes())
        cls.catalog = Catalog.published()

    def test_issued_original_clip_and_six_sdk_routes(self):
        _, rows, statuses, source = video_character_campaign(self.dir, CLIENTS, self.catalog)
        self.assertEqual((len(rows), statuses, source["revision"]), (28, {"200":20, "404":6, "400":2}, 636))
        creates = {(sdk,row["reply"]["id"]) for sdk,row in rows
                   if row["method"] == "POST" and row["path"] == "/v1/videos/characters" and row["status"] == 200}
        self.assertEqual({sdk for sdk,_ in creates}, set(CLIENTS))
        self.assertEqual({asset for _,asset in creates}, set(self.proof["stored_references"]))

    def test_mutated_file_tenant_and_parsed_model(self):
        sdk = "python-3.55.1"
        prior = self.wire["actors"]["python-2.33.0"]["asset"]
        for label in ("file", "sdk", "owner", "retrieved", "name limit"):
            with self.subTest(label=label):
                actor = deepcopy(self.wire["actors"][sdk])
                rows = actor["rows"]
                if label == "file":
                    rows[0]["form"]["video"]["sha256"] = "f" * 64
                elif label == "sdk":
                    rows[0]["sdk_version"] = "0.0.0"
                elif label == "owner":
                    rows[2]["role"] = "owner"
                elif label == "retrieved":
                    rows[1]["parsed"]["name"] = "別の名前"
                else:
                    rows[4]["form"]["name"] = "影" * 80
                with self.assertRaises(ValueError):
                    check_actor(actor, sdk, prior, self.proof["original_video_sha256"],
                                self.proof["clip_bytes"], self.catalog)

    def test_reject_tool_spoofing_and_independent_chat_drift(self):
        asset = self.wire["actors"]["python-2.8.1"]["asset"]
        for label in ("wrong lookup", "answer leaked into prompt", "wrong tool id", "wrong refill", "peer answer"):
            with self.subTest(label=label):
                control = deepcopy(self.wire["tool"])
                first, fetched, finish, peer = control["rows"]
                if label == "wrong lookup":
                    fetched["path"] += "a"
                elif label == "answer leaked into prompt":
                    first["request"]["messages"][0]["content"] += asset["name"]
                elif label == "wrong tool id":
                    finish["request"]["messages"][2]["tool_call_id"] = "call_wrong"
                elif label == "wrong refill":
                    finish["request"]["messages"][2]["content"] = json.dumps(dict(asset, name="Other"))
                else:
                    peer["reply"]["choices"][0]["message"]["content"] = "41"
                with self.assertRaises(ValueError):
                    tool_packets(control, asset, self.catalog)


if __name__ == "__main__":
    unittest.main()
