"""Verify receipts and both image identities without reading a device or a package."""
from pathlib import Path
import hashlib
import json
import re


def digest(data):
    wire = json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
    return hashlib.sha256(wire.encode()).hexdigest()


if not __debug__:
    raise SystemExit("Assertions required")
here = Path(__file__).resolve().parent
row = json.loads((here / "host.json").read_bytes())
engine = json.loads((here.parent / "native-sip-audio-20261227" / "host.json").read_bytes())
assert "Thor" in row["model"] and row["arch"] == "aarch64"
images = row["images"]
control = images["control"]
programs = control["files"]
assert set(programs) == {"bin/q4t" + suffix for suffix in (
    "", "-guardian", "-ingress", "-cuda-probe", "-device-control",
    "-resource-control", "-resource-enter")}
assert len(set(programs.values())) == 7
assert all(re.fullmatch(r"[0-9a-f]{64}", value)
           for value in [*programs.values(), row["verifier"]])
assert control == dict(entry="bin/q4t", files=programs, tls=True,
                       format="q4t-managed-control-v1")
assert images == dict(format="q4t-managed-images-v1", control=control,
                      live_workers=engine["selection"],
                      controller_sha256=programs["bin/q4t-guardian"],
                      dispatcher_sha256=programs["bin/q4t"],
                      control_manifest_sha256=digest(control),
                      engine_images_sha256=digest(engine["selection"]))
assert images["engine_images_sha256"] == engine["candidate"]["manifest_sha256"]
assert row["result"] == dict(images_sha256=digest(images), model_actions=False,
                             deployment_authorized=False)
assert row["control_sources"] == 125 and row["inventory"] == 42
assert len(set(row["control_rejections"])) == len(row["control_rejections"]) == 26
names = list(programs) + ["engine/q4t"] + ["engine/" + name for name in engine["selection"]["files"]]
expected = {action + " " + name for name in names for action in ("missing", "replaced", "alias")}
expected.update({"overwrite", "wrong engine pin", "wrong control pin", "nested", "extra bin",
                 "extra engine", "edited inventory", "legacy release decision", "legacy engine version",
                 "legacy service version", "legacy interpreter", "unexpected controller",
                 "unknown engine path", "changed worker", "extra source tree",
                 "wrong dispatcher", "wrong Guardian"})
assert set(row["rejections"]) == expected and len(row["rejections"]) == len(expected) == 50
assert row["legacy_directions"] == 2 and row["legacy_changes"] == dict(directions=2, denied=27)
assert row["selection"] == [[363, 149], [153, 56]]
assert row["versions"] == dict(matches=26, rejections=55, interrupted=3)
assert row["deployment"] == dict(comparisons=32, fixtures=15, rejections=132, starts=2)
assert row["files_verified"] == 42 and row["registration"] == "rev796 STOPPED"
print("Checked 11 program identities and 50 rejections. No deployment authorized.")
