"""Keep live error contexts separate from offline typed client replays."""
import csv
import io
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import REG, ROLES, read, verify


def matrix(data):
    verify(data)
    out = io.StringIO()
    methods = csv.writer(out, lineterminator="\n")
    methods.writerow(("method", "path", "role", "sdk", "device_error_context",
                      "replay_modes", "error_class", "status", "code", "checkpoint",
                      "extra_post", "invalid_lookup_rejections"))
    business = read(REG / "managed.json")
    live = 0
    for role in ROLES:
        record, = [p for p in business["packages"] if p["role"] == role]
        for sdk, result in sorted(data["results"].items()):
            modes = result["cases"][role + "/denied"]
            context = ""
            if sdk == "python-" + record["metrics"]["official_python"]:
                context = "cross_tenant/404/object_not_found"
                live += 1
            sample = next(iter(modes.values()))
            methods.writerow(("GET", "/responses/{response_id}", role, sdk, context,
                              " ".join(modes), sample["exception"], sample["status"], sample["code"],
                              sample["position"], sample["calls"].count("POST") - 1, 2 * len(modes)))
    assert live == 2
    return out.getvalue()


if __name__ == "__main__":
    output = matrix(read(HERE / "observed.json"))
    if sys.argv[1:] == ["--write"]:
        with (HERE / "lookup.csv").open("x") as file:
            file.write(output)
    else:
        assert len(sys.argv) == 1
        assert output == (HERE / "lookup.csv").read_text()
    print("Verified 2 live SDK contexts and 12 package / SDK combinations.")
