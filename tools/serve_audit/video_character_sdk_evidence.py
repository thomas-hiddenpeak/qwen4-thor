"""Attribute six issued video-character client sessions and the real Chat tool round trip."""
from collections import Counter
import json
from pathlib import Path
import re

from .producer_sdk_evidence import require
from .video_character_business import check_actor, sha


def tool_packets(control, asset, catalog):
    sdk = "python-3.55.1"
    require(control["sdk"] == sdk and control["resource"] == asset and control["argument_id"] == asset["id"]
            and control["function"] == "get_video_character" and control["resolved"] == {"name": asset["name"]}
            and control["independent"] == "42", "Video lookup or independent control failed")
    rows = control["rows"]
    chat = ("POST", "/chat/completions")
    require(len(rows) == 4 and [catalog.match(row, client=sdk) for row in rows] ==
            [chat, ("GET", "/videos/characters/{character_id}"), chat, chat],
            "Incomplete video tool exchange")
    for row, role in zip(rows, ("owner", "owner", "owner", "peer")):
        require((row["role"],row["sdk_language"],row["sdk_version"],row["status"],row["mime"],row["query"]) ==
                (role,"python","3.55.1",200,"application/json","")
                and re.fullmatch(r"req-[0-9a-f]{32}",row["trace"])
                and re.fullmatch(r"[0-9a-f]{64}",row["reply_sha256"]),
                "Invalid video Chat client, trace or response")
    first, read, finish, peer = rows
    choice, = first["reply"]["choices"]
    call, = choice["message"]["tool_calls"]
    tool, = first["request"]["tools"]
    require(choice["finish_reason"] == "tool_calls" and tool["type"] == call["type"] == "function"
            and tool["function"]["name"] == call["function"]["name"] == control["function"]
            and first["request"]["tool_choice"] == {"type":"function","function":{"name":control["function"]}}
            and json.loads(call["function"]["arguments"]) == {"id":asset["id"]},
            "Model did not request the registered character")
    require(read["path"] == "/v1/videos/characters/" + asset["id"] and read["reply"] == asset
            and read["request"] is None, "Tool handler returned a different resource")
    completion = finish["request"]
    before = first["request"]["messages"]
    messages = completion["messages"]
    require(len(before) == 1 and before[0]["role"] == "user" and asset["id"] in before[0]["content"]
            and asset["name"] not in json.dumps(before,ensure_ascii=False)
            and len(messages) == 3 and messages[0] == before[0] and messages[1]["role"] == "assistant"
            and messages[1]["tool_calls"] == [call] and messages[2]["role"] == "tool"
            and messages[2]["tool_call_id"] == call["id"] and json.loads(messages[2]["content"]) == asset
            and completion["tool_choice"] == "none" and completion["tools"] == [tool]
            and completion["response_format"]["json_schema"]["strict"] is True,
            "The actual fetched character was not submitted to the structured completion")
    answer, = finish["reply"]["choices"]
    independent, = peer["reply"]["choices"]
    require(answer["finish_reason"] == independent["finish_reason"] == "stop"
            and json.loads(answer["message"]["content"]) == control["resolved"]
            and independent["message"]["content"].strip() == control["independent"]
            and len(peer["request"]["messages"]) == 1 and "6 and 7" in peer["request"]["messages"][0]["content"],
            "Model returned a different character or independent answer")
    return [(sdk, row) for row in rows]


def video_character_campaign(directory, clients, catalog):
    receipt = directory / "issued.json"
    proof = json.loads(receipt.read_bytes())
    key = directory.parent / "serve-vector-batch-presentation-20261130/delivery.json"
    delivery = json.loads(key.read_bytes())
    publication = delivery["publication"]
    runtime, guard = proof["runtime"], proof["guard"]
    require(proof["publication"] == publication and proof["status"] == publication["status"] == runtime["status"] == "PASS"
            and proof["issued_revision"] == publication["publication_revision"]
            and proof["engine"] == publication["engine"] and proof["ingress"] == delivery["cancelled_vector_batches"]["ingress"]
            and proof["protected_paths"] == 20 and runtime["starts"] == 1 and runtime["model_exit"] == 0
            and runtime["unchanged_default"] and runtime["ports_free"] and set(proof["sdk_versions"]) == set(clients)
            and guard["status"] == "COMPLETED" and guard["backend"] == "nvml" and guard["inherited"] and guard["released"]
            and guard["returncode"] == 0 and guard["samples"] == proof["healthy_nvml_samples"] > 0,
            "Video SDK evidence refers to another release, failed workload or incomplete lease")
    wire_file = directory / "sdk-wire.json"
    raw = wire_file.read_bytes()
    require(sha(raw) == proof["wire_sha256"], "Video SDK wire file changed")
    wire = json.loads(raw)
    original = directory.parent / "serve-video-characters-20261125/moving-robot.mp4"
    clip_digest = sha(original.read_bytes())
    meta = json.loads(original.with_suffix(".json").read_bytes())
    require(proof["original_video_sha256"] == clip_digest == meta["encoded_sha256"]
            and proof["clip_bytes"] == original.stat().st_size == meta["encoded_bytes"],
            "Character source clip is not the retained original")
    packets, prior, ids = [], {}, set()
    require(set(wire["actors"]) == set(clients) and len(clients) == 6, "Incomplete video SDK tenants")
    for i, sdk in enumerate(proof["sdk_versions"]):
        owner = "alpha" if i % 2 == 0 else "beta"
        actor = wire["actors"][sdk]
        check_actor(actor, sdk, prior.get(owner), clip_digest, proof["clip_bytes"], catalog)
        asset = actor["asset"]
        require(asset["id"] not in ids and asset["id"] in proof["stored_references"],
                "Registered reference missing or repeated")
        stored = proof["stored_references"][asset["id"]]
        require((stored["scope"],stored["sha256"],stored["bytes"],stored["width"],stored["height"],stored["duration_ns"]) ==
                (owner,clip_digest,proof["clip_bytes"],meta["width"],meta["height"],round(meta["seconds"]*1e9))
                and stored["chunks"] > 0, "Stored video differs from the original upload or tenant")
        ids.add(asset["id"])
        prior[owner] = asset
        for row in actor["rows"]:
            if row["status"] != 200:
                code = "object_not_found" if row["status"] == 404 else (
                    "invalid_file_video" if row["form"]["video"]["sha256"] != clip_digest else "invalid_request")
                require(row["error_code"] == code, "Wrong cross-tenant or invalid upload error")
            packets.append((sdk, row))
    require(set(proof["stored_references"]) == ids and len(ids) == proof["registered_characters"] == 6,
            "Unexpected retained character object")
    asset = wire["actors"]["python-2.8.1"]["asset"]
    require(proof["control_asset"] == asset["id"], "Tool resolved a different registered character")
    packets.extend(tool_packets(wire["tool"], asset, catalog))
    codes = dict(Counter(str(row["status"]) for _,row in packets))
    require(codes == proof["statuses"] == {"200":20,"400":2,"404":6}
            and len({row["trace"] for _,row in packets}) == len(packets) == runtime["requests"]
            == runtime["recorded_requests"] == proof["real_sdk_http_requests"] == 28,
            "Duplicate video request, unexpected status or lost trace")
    source = dict(revision=proof["issued_revision"], manifest=publication["primary"], requests=len(packets),
                  transport="native TLS, six stock SDKs, two authenticated tenants",
                  receipt=str(receipt.relative_to(directory.parent)), receipt_sha256=sha(receipt.read_bytes()),
                  wire=str(wire_file.relative_to(directory.parent)), wire_sha256=sha(raw))
    return "video-character-sdk", packets, codes, source
