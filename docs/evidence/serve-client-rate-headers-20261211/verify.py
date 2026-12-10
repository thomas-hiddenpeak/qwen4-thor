"""Check the recorded responses of six official clients and the scoped CPU tests."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSIONS = {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
            "node-6.34.0", "node-7.47.0"}


def require(condition, description):
    if not condition:
        raise ValueError(description)


def check_response(mode, case, result):
    limited = case == "limited"
    require(result["status"] == (429 if limited else 200), "HTTP status")
    if limited:
        require(result["code"] == "client_rpm_exhausted", "rate rejection")
    else:
        require(result["model"] == "quota-fixture", "registered catalog model")
    headers = result["headers"]
    if mode == "before":
        require(headers == {}, "original wire had no quota feedback")
        return
    other = case == "beta"
    expected = {
        "x-ratelimit-limit-requests": "1",
        "x-ratelimit-remaining-requests": "1" if other else "0",
        "x-ratelimit-limit-tokens": "100",
        "x-ratelimit-remaining-tokens": "100" if other else "68",
    }
    if other:
        expected.update({"x-ratelimit-reset-requests": "0ms",
                         "x-ratelimit-reset-tokens": "0ms"})
    else:
        reset = headers["x-ratelimit-reset-requests"]
        require(reset.endswith("ms") and reset[:-2].isdigit()
                and 0 < int(reset[:-2]) <= 60_000, "active request window")
        expected["x-ratelimit-reset-requests"] = reset
    require(headers == expected, f"{case} client budget")


def main():
    receipt = json.loads((HERE / "cpu.json").read_bytes())
    raw = (HERE / "sdk-http.json").read_bytes()
    wire = json.loads(raw)
    require(hashlib.sha256(raw).hexdigest() == receipt["sdk_http_sha256"],
            "raw SDK evidence digest")
    require(wire["base"] == receipt["baseline_commit"], "baseline revision")
    require(set(wire["sdks"]) == {"before", "after"}, "candidate and baseline")
    for mode, program in wire["sdks"].items():
        require(set(program["calls"]) == VERSIONS, "six pinned clients")
        require(program["http_requests"] == 18, "requests per program")
        for tag, client in program["calls"].items():
            require(client["version"] == tag.split("-", 1)[1], "SDK version")
            require(set(client["calls"]) == {"alpha", "beta", "limited"},
                    "two clients and a real admission rejection")
            for case, response in client["calls"].items():
                check_response(mode, case, response)
    require(len(set(receipt["host_tests"])) == 8 and
            len(set(receipt["gateway_tests"])) == 15, "targeted case counts")
    require(receipt["model_loads"] == 0, "CPU evidence scope")
    print("Verified 36 HTTP requests across six SDK versions and 23 CPU cases.")


if __name__ == "__main__":
    main()
