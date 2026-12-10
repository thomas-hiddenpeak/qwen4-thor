"""Verify both native HTTPS quota exchanges, including the complete streamed answers."""
import gzip
import hashlib
import json
from pathlib import Path
import re


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def check(directory):
    record = json.loads((directory / "native-tls.json").read_bytes())
    revision = record["revision_at_test"]
    require(record["model_starts"] == 2 and record["generations"] == 4 and
            record["public_requests"] == 12, "Coverage of both native programs")
    require(record["nvml_samples"] > 0 and record["final_gpu_pids"] == [] and
            record["twenty_protected_files_unchanged"], "Device cleanup")
    require(set(record["programs"]) == {"primary", "fallback"}, "Program roles")
    engines = set()
    for role, program in record["programs"].items():
        engines.add(program["engine"])
        raw = (directory / f"native-{role}-http.jsonl.gz").read_bytes()
        require(hashlib.sha256(raw).hexdigest() == program["compressed_wire_sha256"],
                f"{role} archive identity")
        content = gzip.decompress(raw)
        require(hashlib.sha256(content).hexdigest() == program["wire_sha256"],
                f"{role} HTTP evidence identity")
        rows = [json.loads(line) for line in content.splitlines()]
        expected = [("alpha", "/v1/models", 200), ("alpha", "/v1/chat/completions", 200),
                    ("alpha", "/v1/models", 200), ("alpha", "/v1/chat/completions", 429),
                    ("beta", "/v1/models", 200), ("beta", "/v1/chat/completions", 200)]
        require([(r["client"], r["path"], r["status"]) for r in rows] == expected,
                f"{role} HTTP cases")
        require(len({r["request_id"] for r in rows}) == 6, f"{role} request identity")
        frames = [line[6:] for line in rows[1]["body"].splitlines() if line.startswith("data: ")]
        require(frames and frames[-1] == "[DONE]" and frames.count("[DONE]") == 1,
                f"{role} stream terminal")
        chunks = [json.loads(frame) for frame in frames[:-1]]
        stream, = [chunk["usage"] for chunk in chunks if chunk.get("usage")]
        choices = [choice for chunk in chunks for choice in chunk.get("choices", [])]
        require(any(choice.get("finish_reason") == "stop" for choice in choices),
                f"{role} stream stop")
        streamed = "".join(choice["delta"].get("content") or "" for choice in choices)
        fixed = json.loads(rows[5]["body"])
        require(fixed["choices"][0]["finish_reason"] == "stop" and
                json.loads(streamed) == json.loads(fixed["choices"][0]["message"]["content"]) ==
                program["stream_answer"] == program["fixed_answer"] == {"revision": revision},
                f"{role} generated release revision")
        require(fixed["usage"] == program["fixed_usage"] and stream == program["stream_usage"],
                f"{role} observed usage")
        for usage in (fixed["usage"], stream):
            require(usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"] and
                    usage["completion_tokens"] > 0, f"{role} logical token count")
        require(json.loads(rows[3]["body"])["error"]["code"] == "client_rpm_exhausted",
                f"{role} authenticated RPM rejection")
        remaining = [4096, 4096 - stream["prompt_tokens"] - rows[1]["payload"]["max_tokens"],
                     4096 - stream["total_tokens"], 4096 - stream["total_tokens"],
                     6000, 6000 - fixed["usage"]["total_tokens"]]
        for index, row in enumerate(rows):
            headers = [(name, value) for name, value in row["headers"] if name.startswith("x-ratelimit-")]
            fields = dict(headers)
            case = program["cases"][index]
            require(len(fields) == len(headers) and fields == case["quota"] and
                    all(row[key] == case[key] for key in ("status", "path", "client")),
                    f"{role} unique quota feedback at request {index + 1}")
            limit = 4096 if row["client"] == "alpha" else 6000
            unused = index in (0, 4)
            require(fields["x-ratelimit-limit-requests"] == "1" and
                    fields["x-ratelimit-remaining-requests"] == ("1" if unused else "0") and
                    fields["x-ratelimit-limit-tokens"] == str(limit) and
                    fields["x-ratelimit-remaining-tokens"] == str(remaining[index]),
                    f"{role} quota arithmetic at request {index + 1}")
            for kind in ("requests", "tokens"):
                name = "x-ratelimit-reset-" + kind
                if index == 1 and kind == "tokens":
                    require(name not in fields, f"{role} pending token reservation")
                else:
                    delay = fields[name]
                    require(re.fullmatch(r"[0-9]+ms", delay) and int(delay[:-2]) <= 60000 and
                            (int(delay[:-2]) == 0) == unused, f"{role} {kind} reset time")
        require(program["model_exit"] == 0 and program["ports_released"] and
                program["protected_files_unchanged"] == 20, f"{role} cleanup")
    require(len(engines) == 2, "Independent model programs")


if __name__ == "__main__":
    check(Path(__file__).resolve().parent)
    print("Verified 12 native HTTPS requests, four real generations, two 429 responses, and cleanup.")
