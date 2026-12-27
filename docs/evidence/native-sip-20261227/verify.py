"""Validate the scoped signaling receipt without a model or a network."""
from collections import Counter
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit("Assertions required")

row = json.loads(Path(__file__).with_name("host.json").read_bytes())
assert row["arch"] == "aarch64" and "Thor" in row["model"]
assert row["mutation_checks"] == 42
assert row["network"] == {"interfaces": ["lo"], "default_routes": 0, "external_calls": 0}
assert set(row["needed"]) == {
    "libssl.so.3", "libcrypto.so.3", "libstdc++.so.6", "libgcc_s.so.1",
    "libc.so.6", "ld-linux-aarch64.so.1"}
assert row["staged"] == ["q4t-live-sip", "q4t-sip-media"] and not row["complete_live_set"]
assert row["installed_before_after"] == "rev796 STOPPED" and not row["registered_candidate"]
assert row["first_attempt"] and all(row["parser"][key] is True for key in ("asan", "ubsan", "passed"))
for digest in [row[k+"_sha256"] for k in ("signal", "media", "publisher")] + [row["parser"]["sha256"]]:
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
tests = set(row["passed"])
assert len(tests) == len(row["passed"]) == 40
assert Counter(test.split(".")[2] for test in tests) == {
    "test_sip_trunk": 12, "test_sip_webhook": 6,
    "test_sip_dialog": 8, "test_sip_outbound": 14}
for name in ("parallel_authenticated_peer_cannot_take_over",
             "partial_frames_and_bad_length_stay_on_their_connection",
             "connection_close_releases_exactly_owned_calls",
             "srtp_two_way_audio_transfer_and_bye", "untrusted_trunks_cannot_publish",
             "publish_after_admission", "transfer_receipt_and_subscription_are_independent"):
    assert any(test.endswith(".test_"+name) for test in tests)
print("Thor host SIP signaling, 40 isolated cases and parser checks verified")
