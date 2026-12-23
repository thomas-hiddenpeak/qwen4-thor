"""Attribute issued Realtime HTTP operations to SDK clients after actual WebSocket redemption."""
from collections import Counter
import hashlib
import json

from .producer_sdk_evidence import require
from .realtime_credential_business import ROUTES
from .realtime_credential_evidence import LEAD, check_exchanges
from tools.serve_live.client_acceptance import phone_query_matches


def credential_campaign(directory, clients, catalog):
    receipt = directory / "delivery.json"
    delivery = json.loads(receipt.read_bytes())
    digests = delivery["evidence_sha256"]

    def read(name):
        raw = (directory / name).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == digests[name], "Credential release input changed")
        return json.loads(raw)

    proof, wire = read("candidate.json"), read("candidate-wire.json")
    capacity, managed = read("capacity.json"), read("managed.json")
    pub = delivery["publication"]
    declaration = delivery["realtime_credentials"]
    runtime, guard = proof["runtime"], proof["guard"]
    require(delivery["stage"] == "stopped_default_and_operator_handoff"
            and pub["status"] == proof["status"] == runtime["status"] == managed["status"] == "PASS"
            and pub["desired"] == "STOPPED" and pub["model_starts"] == 0 and pub["primary"] != pub["fallback"]
            and pub["publication_revision"] > proof["preceding_publication"] == delivery["previous_revision"]
            and pub["engine"] == proof["candidate"] == capacity["candidate"] == declaration["engine"]
            and proof["ingress"] == capacity["ingress"] == declaration["ingress"]
            and capacity["protocol"] == declaration["protocol"]
            and all(pub[k] == managed["packages"][k]["manifest"] for k in ("primary","fallback"))
            and capacity["real_starts"] == 2 and managed["measured_model_starts"] == 4
            and runtime["starts"] == 1 and runtime["ports_free"] and runtime["unchanged_default"] and runtime["model_exit"] == 0
            and guard["status"] == "COMPLETED" and guard["backend"] == "nvml" and guard["inherited"]
            and guard["released"] and guard["nvml_ok"] > 0 and proof["wire_sha256"] == digests["candidate-wire.json"],
            "Credential observations and issued package identities differ")
    rows = check_exchanges(wire["issued"], wire["redeemed"], clients, proof["issuers"],
                           proof["source_audio"], proof["translation_audio"], catalog, phone_query_matches)
    accessors = Counter(item["accessor"] for sdk in clients for item in wire["issued"][sdk].values())
    require(len(rows) == proof["grant_requests"] == proof["discrete_websockets"] == declaration["real_issuances"] == 24
            and accessors == proof["accessors"] == {"resource":21, "generic":3}, "SDK credential coverage differs")
    controls = wire["side_traffic"]
    denials, chat, asr = controls["ordinary_scope_checks"], controls["independent_chat"], controls["independent_asr"]
    issued_traces = {row["trace"] for _,row in rows}
    control_traces = {entry["trace"] for entry in [*denials,chat,asr]}
    require(len(denials) == 2
            and {(item["method"], item["path"]) for item in denials} ==
                {("GET", "/v1/models"), ("POST", "/v1/realtime/client_secrets")}
            and all(item["status"] == 401 and item["code"] == "gateway_unauthorized"
                    and item["scope"] == "restricted bearer" for item in denials)
            and (chat["method"], chat["path"]) == ("POST", "/v1/chat/completions")
            and (asr["method"], asr["path"]) == ("POST", "/v1/audio/transcriptions")
            and chat["status"] == asr["status"] == 200 and asr["wav_sha256"] == wire["redeemed"][LEAD]["translation"]["wav_sha256"]
            and len(control_traces) == proof["corroborating_http"] == 4 and not issued_traces.intersection(control_traces)
            and runtime["recorded_requests"] == runtime["requests"] == len(rows) + len(control_traces),
            "Supporting traffic was lost or counted as a credential issuance")
    source = dict(revision=pub["publication_revision"], manifest=pub["primary"], requests=len(rows),
                  observed="qualified candidate before issuance", transport="native TLS and redeemed WebSockets",
                  methods=["POST "+path for path in ROUTES.values()], sdk_accessors=dict(accessors),
                  separate_websockets=24, separate_http_controls=4,
                  wire=str((directory/"candidate-wire.json").relative_to(directory.parent)), wire_sha256=proof["wire_sha256"],
                  receipt=str(receipt.relative_to(directory.parent)), receipt_sha256=hashlib.sha256(receipt.read_bytes()).hexdigest())
    return "realtime-credential-issuance", rows, dict(Counter(str(row["status"]) for _,row in rows)), source
