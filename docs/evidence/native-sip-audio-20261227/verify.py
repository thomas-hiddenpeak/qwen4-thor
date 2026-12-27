"""Check the encrypted SIP media receipt without starting a worker."""
from pathlib import Path
import hashlib
import json
import re

if not __debug__:
    raise SystemExit("Assertions required")
here = Path(__file__).resolve().parent
row = json.loads((here/"host.json").read_bytes())
old = json.loads((here.parent/"native-engine-kit-20261227"/"host.json").read_bytes())
assert row["arch"] == "aarch64" and "Thor" in row["model"]
assert row["registration"] == "rev796 STOPPED" and row["inventory"] == 42
previous = old["engine"]["selection"]
selection = row["selection"]
worker = "q4t-sip-media"
image = selection["files"][worker]
assert image != previous["files"][worker] and re.fullmatch("[a-f0-9]{64}", image)
assert selection == {**previous, "files": {**previous["files"], worker: image}}
data = json.dumps(selection, sort_keys=True, separators=(",", ":")) + "\n"
assert row["candidate"] == dict(manifest_sha256=hashlib.sha256(data.encode()).hexdigest(),
                                deployment_authorized=False, model_actions=False)
assert row["blocked"] == {"q4t-live-sip": "libssl.so.3", worker: "loader",
                          "q4t-live-webrtc": "libgstwebrtc-1.0.so.0"}
assert re.fullmatch("[a-f0-9]{64}",row["system_opus"])
assert "libc.so.6" in row["needed"] and set(row["needed"]) <= {
    "libstdc++.so.6", "libm.so.6", "libgcc_s.so.1", "libc.so.6", "ld-linux-aarch64.so.1"}
assert row["previous_assertions"] == ["test_absent_codec_plugins_are_local_media_failure",
                                      "test_missing_optional_generator_preserves_voice"]
tests = row["tests"]
assert len(set(tests)) == len(tests) == 48
assert {t.split(".")[2] for t in tests} == {"test_sip_"+s for s in
                                           ("media","dtmf","dialog","outbound")}
assert {t.split(".")[-1] for t in tests} >= {
    "test_declines_multiple_video_ports_but_accepts_audio",
    "test_no_opus_library_and_rtp_clocks",
    "test_no_plugins_bidirectional_voice_and_loaded_objects",
    "test_voice_and_keys_without_plugins", "test_opus_with_separate_rtcp",
    "test_pcma_with_multiplexed_rtcp", "test_isolated_frame_drains_while_call_stays_connected",
    "test_reorders_authenticated_extensions_padding_and_sequence_wrap",
    "test_split_clocks_receive_reports_before_sending",
    "test_early_audio_wrong_source_key_and_replayed_packets_remain_silent",
    "test_answer_keeps_two_speech_payloads_and_remote_switches",
    "test_declines_answers_outside_local_offer"}
print("SIP media receipt checked. System Opus and the other two workers still block release.")
