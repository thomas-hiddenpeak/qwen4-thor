"""Replay the installed SDK clients' real tool responses, quota accounting and 429s."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.evalscope.nvml_process_query import verify_lease_samples


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def check(directory):
    report = json.loads((directory / "managed.json").read_bytes())
    captured = (directory / "managed.http.json.gz").read_bytes()
    packages = (directory / "packages.json").read_bytes()
    require(hashlib.sha256(captured).hexdigest() == report["captured_sha256"] and
            hashlib.sha256(packages).hexdigest() == report["packages_sha256"], "Capture identity")
    pkgs = json.loads(packages)["programs"]
    archive = json.loads(gzip.decompress(captured))
    samples = archive["samples"]
    verify_lease_samples(archive["lease"], samples)
    require(len(samples) == report["strict_samples"] and samples[-1]["pids"] == [] and
            (report["model_starts"], report["model_requests"], report["http_requests"]) == (2, 6, 22),
            "Two supervised services and their GPU lease")
    require(set(report["cases"]) == set(archive["roles"]) == {"primary", "fallback"}, "Service roles")
    revision = report["revision"]
    model_pids = set()
    for role, case in report["cases"].items():
        require(case["package"] == pkgs[role]["manifest"] and case["binary"] == pkgs[role]["executable"] and
                case["ingress"] == pkgs[role]["ingress"] and case["model_generation"] == 1 and
                case["normal_stop"] and case["ports_free"] and case["owned_pids_gone"], f"{role} service")
        model_pids.add(case["model_pid"])
        wires, quotas = {}, {}
        for name, entry in archive["roles"][role].items():
            data = base64.b64decode(entry["base64"], validate=True)
            require(hashlib.sha256(data).hexdigest() == entry["sha256"], f"{role} {name}")
            quotas[name] = entry.get("quota", {})
            if name in ("browser-call", "browser-stream", "quota-peer-stream"):
                lines = [line[6:] for line in data.splitlines() if line.startswith(b"data: ")]
                if name == "quota-peer-stream":
                    require(lines and lines[-1] == b"[DONE]" and lines.count(b"[DONE]") == 1,
                            f"{role} peer stream terminal")
                    lines.pop()
                wires[name] = [json.loads(line) for line in lines]
            else:
                wires[name] = json.loads(data)
        gateway = case["gateway"]
        observed = wires["observed-processes"]
        require(all(gateway[k] == observed[k] for k in ("gateway_pid", "gateway_start_ticks",
                    "ingress_pid", "ingress_start_ticks", "listener_inode", "ingress_sha256")) and
                gateway["ingress_sha256"] == pkgs[role]["ingress"] and
                len({case["model_pid"], gateway["gateway_pid"], gateway["ingress_pid"]}) == 3 and
                0 < gateway["gateway_start_ticks"] <= gateway["ingress_start_ticks"] and
                gateway["listener_inode"] > 0 and observed["engine_sha256"] == case["binary"] and
                0 < observed["model_pid"] == case["model_pid"], f"{role} verified gateway listener")
        expected_status = [201, 200, 200, 200, 200, 200, 404, 200, 200, 429, 200]
        require(case["http_statuses"] == expected_status and
                wires["quota-peer-rejected"]["error"]["code"] == "client_rpm_exhausted" and
                wires["foreign-history"]["error"]["code"] == "object_not_found", f"{role} HTTP statuses")
        call, = [e["item"] for e in wires["browser-call"] if e["type"] == "thread.item.done" and
                 e["item"]["type"] == "client_tool_call"]
        filled, = [e["item"] for e in wires["browser-stream"] if e["type"] == "thread.item.replaced" and
                   e["item"]["id"] == call["id"]]
        stored = [out for r in wires["stored-responses"] for out in r["output"]]
        final, = [out for out in stored if out["type"] == "message" and out["id"] == case["assistant"]]
        require(call["name"] == "read_release" and filled["call_id"] == call["call_id"] == case["call"] and
                filled["output"] == {"revision": revision} and case["tool_runs"] == 1 and
                json.loads(final["content"][0]["text"]) == json.loads(case["answer"]) == filled["output"],
                f"{role} tool result and stored answer")
        chunks = wires["quota-peer-stream"]
        usage, = [c["usage"] for c in chunks if c.get("usage")]
        choices = [c for chunk in chunks for c in chunk.get("choices", [])]
        require(usage == case["quota_usage"] and usage["total_tokens"] == usage["prompt_tokens"] +
                usage["completion_tokens"] and any(c.get("finish_reason") == "stop" for c in choices) and
                json.loads("".join(c["delta"].get("content") or "" for c in choices)) ==
                case["quota_answer"] == {"revision": revision}, f"{role} peer generation")
        stream = quotas["quota-peer-stream"]
        require(stream["x-ratelimit-limit-requests"] == "1" and stream["x-ratelimit-remaining-requests"] == "0" and
                stream["x-ratelimit-limit-tokens"] == "6000" and "x-ratelimit-reset-tokens" not in stream and
                int(stream["x-ratelimit-remaining-tokens"]) == 6000 - usage["prompt_tokens"] - 96, f"{role} reservation")
        for label in ("quota-peer-settled", "quota-peer-rejected"):
            fields = quotas[label]
            require(fields["x-ratelimit-remaining-requests"] == "0" and
                    int(fields["x-ratelimit-remaining-tokens"]) == 6000 - usage["total_tokens"] and
                    fields["x-ratelimit-reset-tokens"].endswith("ms"), f"{role} {label}")
        other = quotas["quota-owner-after-429"]
        require(other["x-ratelimit-limit-requests"] == "30" and other["x-ratelimit-limit-tokens"] == "60000" and
                int(other["x-ratelimit-remaining-requests"]) > 0 and int(other["x-ratelimit-remaining-tokens"]) > 6000,
                f"{role} separate client budget")
    require(model_pids == {pid for sample in samples for pid in sample["pids"]}, "GPU process ownership")


if __name__ == "__main__":
    check(HERE)
    print("Verified both supervised programs, two real tool callbacks, two isolated 429s, and six generations.")
