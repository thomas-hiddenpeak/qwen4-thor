"""Attribute the archived rev574 SDK responses to the original Live recording."""

import csv
import hashlib
import json
import re

from .producer_sdk_evidence import require
from .render_sdk_matrix import sha


MATRIX = "serve-sdk-method-matrix-20261127"
ORIGINAL = "serve-live-recording-http-20261123/result.json"
OPERATION = ("GET", "/live/sessions/{session_id}/content")


def downloads(original, device, delivery, binding, accessors, clients, catalog):
    """Join the original WAV, the two capacities and the later issued packages."""
    published = delivery["publication"]
    require(published["status"] == "PASS" and published["desired"] == "STOPPED"
            and published["publication_revision"] == binding["publication"] == 574
            and published["primary"] == binding["release_manifest"]
            and delivery["direct_recording"] == "recording-device.json",
            "Recording publication differs")
    for role in ("primary", "fallback"):
        package = delivery["packages"][role]
        require(package["manifest"] == published[role]
                and package["engine"] == published["engine"] == device["engine"] == binding["engine"]
                and package["ingress"] == device["ingress"] == binding["ingress"],
                "Recording download engine or ingress differs")
    source = original["source_evidence"]
    observed = original["observation"]
    wave = observed["wave"]
    stored = device["real_recording"]
    audio = binding["source_audio"]
    session_id = wave["id"]
    require(re.fullmatch(r"live_[0-9a-f]{32}", session_id) and session_id == binding["session_id"]
            and observed["business"]["session_id"] == session_id
            and wave["status"] == 200 and wave["other_client"] == 404
            and original["default_unchanged"] and stored["original_store_unchanged"]
            and stored["original_status"] == "PASS"
            and stored["original_sdk"] == source["sdk.json"]
            and stored["original_lease"] == source["lease/exit.json"]
            and stored["original_receipt"] == source["result.json"],
            "Source recording or session identity differs")
    require(source["recording.wav"] == stored["sha256"] == wave["sha256"] == audio["sha256"]
            and audio["bytes"] == wave["bytes"] == stored["bytes"]
            and (audio["frames"], audio["sample_rate"]) == (observed["frames"], observed["sample_rate"])
            and audio["channels"] == audio["sample_bytes"] == 2
            and audio["bytes"] == 44 + audio["channels"] * audio["frames"] * audio["sample_bytes"],
            "Recorded WAV identity or PCM framing differs")
    completed = device["final"]
    require(completed["status"] == "PASS" and completed["default_unchanged"]
            and completed["starts"] == 2 and completed["queries"] > 0
            and completed["generation_requests"] == 0 and completed["business_requests"] == 18
            and completed["result_sha256"] == binding["source_result"]
            and completed["lease_sha256"] == binding["source_lease"]
            and binding["stage"] == "reconstruction_of_previous_qualified_downloads"
            and binding["model_starts_this_replay"] == 0,
            "Recording device receipt differs")
    verb, expected_path = OPERATION
    path = "/v1" + expected_path.replace("{session_id}", session_id)
    require(binding["operation"] == [verb, path] and set(binding["requests"]) == {"primary", "light"}
            and set(device["profiles"]) == set(binding["requests"]), "Recording route or capacity differs")
    packets = []
    seen = {profile[key]["trace"] for profile in device["profiles"].values()
            for key in ("direct_401", "catalog")}
    require(len(seen) == 4, "Independent control traces overlap")
    for role in ("primary", "light"):
        profile = device["profiles"][role]
        require(profile["capacity"]["mtp_enabled"] is (role == "primary")
                and profile["actual_configuration"]["mtp_enabled"] is (role == "primary")
                and profile["direct_401"]["status"] == 401 and profile["foreign_download"] == 404
                and profile["shutdown_inflight"] == profile["shutdown_charged_bytes"] == 0,
                "Capacity, client isolation or drain differs")
        rows = profile["sdk"]
        links = binding["requests"][role]
        require(len(rows) == len(links) == len(clients), "Incomplete client downloads")
        by_client = set()
        for link, reply in zip(links, rows, strict=True):
            client = reply["language"] + "-" + reply["sdk"]
            trace = reply["trace"]
            raw = (json.dumps(reply, ensure_ascii=False, indent=2) + "\n").encode()
            require(client in clients and client not in by_client and client == link["sdk"]
                    and reply["mode"] == link["mode"] == accessors.get(client)
                    and reply["mode"] in ("generic", "resource")
                    and reply["status"] == 200 and reply["bytes"] == audio["bytes"]
                    and reply["sha256"] == audio["sha256"] and trace == link["trace"]
                    and re.fullmatch(r"req-[0-9a-f]{32}", trace) and trace not in seen
                    and hashlib.sha256(raw).hexdigest() == link["source_sha256"],
                    "Recording response, SDK accessor or trace differs")
            seen.add(trace)
            by_client.add(client)
            exchange = dict(method=verb, path=path, status=reply["status"], trace=trace)
            # The Node actor verified the entire URL, the Python hook its path.
            if reply["language"] == "node":
                exchange["query"] = ""
            require(catalog.match(exchange, client=client) == OPERATION, "Public recording method differs")
            packets.append((client, exchange))
    require(len(packets) == completed["signed_downloads"] == 12, "Recording count differs")
    return packets


def recording_campaign(evidence, clients, catalog):
    directory = evidence / MATRIX
    paths = [evidence / ORIGINAL, directory / "recording-device.json",
             directory / "delivery.json", directory / "recording-sdk-binding.json"]
    original, device, delivery, binding = [json.loads(p.read_bytes()) for p in paths]
    archive = directory / "recording-actors"
    plan_path = archive / "device-plan.json"
    plan = json.loads(plan_path.read_bytes())
    require(sha(plan_path) == binding["source_plan"]
            and plan["published_revision"] == device["capacity_source"]
            and plan["binary"] == device["engine"] and plan["gateway"] == device["ingress"]
            and plan["historical_wave"] == original["observation"]["wave"]
            and plan["profiles"] == {r: p["capacity"] for r, p in device["profiles"].items()},
            "Original recording device plan differs")
    paths.append(plan_path)
    for name in ("download-candidate.py", "download-candidate.mjs"):
        actor = archive / name
        require(sha(actor) == binding["reader_sha256"][name], "Archived SDK reader differs")
        paths.append(actor)
    with (directory / "methods.csv").open(newline="") as table:
        row, = (r for r in csv.DictReader(table) if (r["method"], r["path"]) == OPERATION)
    packets = downloads(original, device, delivery, binding, row, clients, catalog)
    source = dict(revision=binding["publication"], manifest=binding["release_manifest"],
                  engine=binding["engine"], ingress=binding["ingress"], requests=len(packets),
                  recording_sha256=binding["source_audio"]["sha256"],
                  transport="authenticated native TLS; route reconstructed from original session and SDK actor",
                  files={str(p.relative_to(evidence)): sha(p) for p in paths})
    return "live-recording-rev574", packets, {"200": len(packets)}, source
