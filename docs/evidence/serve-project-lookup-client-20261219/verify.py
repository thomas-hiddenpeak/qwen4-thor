"""Check the archived SDK observations without loading an SDK or any model."""
import json
from pathlib import Path


here = Path(__file__).resolve().parent
observed = json.loads((here / "observation.json").read_bytes())
old = observed["before_suite"]
assert (old["tests"], old["errors"], old["failures"]) == (32, 13, 5)
assert len(old["diagnostics"]) == 18
assert len({row.split()[1] for row in old["diagnostics"]}) == 15
assert observed["after_suite"] == dict(tests=35, errors=0, failures=0)
assert sorted(s["version"] for s in observed["sdk"]) == ["2.33.0", "2.8.1", "3.42.1", "3.55.1"]

for sdk in observed["sdk"]:
    for version in ("before", "after"):
        previous = version == "before"
        rows = sdk[version]
        assert set(rows) == {"307", "308", "query"}
        for code in (307, 308):
            row = rows[str(code)]
            post = 400 if previous else code
            turn = ["POST"] * (5 if previous else 3) + ["GET"]
            assert row["sends"] == turn * 2 + ["GET"]
            assert row["outcomes"] == [post, post, "pending", post, post, "cut", code,
                                       "proof", "proof"]
            assert row["reads"] == 1
        assert rows["query"] == dict(sends=["POST"] * (2 if previous else 0),
                                     outcomes=[400 if previous else "query"] * 2, reads=0)

package = json.loads((here.parent / "serve-mcp-interrupted-20261219/readback.json").read_bytes())
assert observed["package"] == dict(archive=package["final_archive_sha256"],
                                   suites=dict(project_query=11, tool_recovery=50,
                                               response_project_receipt=35))
issued = json.loads((here.parent / "serve-combined-delivery-20261217/issued.json").read_bytes())
installed = observed["installed"]
assert all(installed[k] == issued["publication"][k] for k in ("primary", "fallback"))
assert installed["responses"] != package["files"]["tools/serve_responses/stream_client.py"]
assert installed["outcome"] == "rejected before creation"
legacy = observed["legacy_reader"]
manifest = here.parent / "serve-response-control-targets-20261218/readback.json"
assert legacy["sha256"] == json.loads(manifest.read_bytes())["files"]["tools/serve_responses/stream_client.py"]
assert legacy["first_candidate"] == "546a6e42b885fa225decabfcd0cd996c19d60caa"
assert legacy["traces"] == [
    [sdk["version"], code, ["POST", "POST"], 400, [], "rejected before creation"]
    for sdk in observed["sdk"] for code in (307, 308)]
print("12 paired SDK scenarios, 32 redirect resends and 8 default-query sends prevented")
