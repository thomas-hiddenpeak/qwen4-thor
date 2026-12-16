"""Recreate the frozen inputs and check the source, page and wire decisions."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from matrix import inputs

GOOD = set("""none one two markers no-pad eight split-eight eight-messages eight-plus-eight
one-pad-even padded-odd chunks extensible limit-chunks mp3-id3 mp3-mpeg aggregate-26214400""".split())
PRIOR_BAD = {"null-data","empty","omit-format","null-format"}
ROLES = {"assistant","system"}
STORED = {name+suffix for name in ("application","stored","helper") for suffix in ("","-original")}
ROUTES = STORED | {"text","messages","chat","preflight","ref-chat","ref-preflight","vision"}


def read(name):
    return json.loads((HERE/name).read_bytes())


def check(data, frozen):
    before, after = data["before"], data["after"]
    assert frozen.keys() == after.keys() == before.keys() and len(after)==62
    total = fixed = 0
    for key, row in after.items():
        old = before[key]
        assert row["input"] == old["input"] == frozen[key]
        assert old["native"] == row["native"]
        code = (200 if key in GOOD else 413 if key in {"single-over","aggregate-26214401"} else 400)
        assert row["native"].startswith(str(code)+" ")
        routes = ROUTES - ({"text","messages"} if "plus" in key else set())
        assert set(row["checks"])==set(old["checks"])==routes
        assert all(v is (key in GOOD) for v in row["checks"].values())
        for route, result in old["checks"].items():
            assert result is (key not in PRIOR_BAD and (key not in ROLES or route in STORED))
            total += 1
            fixed += int(result != row["checks"][route])
        if "text" in routes:
            assert row["standard"] is (old["standard"] and key!="nine")
    assert total==802 and fixed==517
    assert after["eight-plus-eight"]["native"]=="200 8 512"
    assert after["aggregate-26214400"]["native"]=="200 2 26214400"
    assert after["split-nine"]["native"].startswith("400 messages[1].content[4] ")
    assert after["nine"]["native"].startswith("400 messages[0].content[8] ")
    assert after["bad-later"]["native"].startswith("400 messages[1].content[1].input_audio.data ")
    assert after["aggregate-26214401"]["native"].startswith("413 messages[1].content[0] ")
    assert after["over-chunks"]["native"].startswith("400 messages[0].content[0].input_audio.format ")
    assert set(data["sdk"])=={"python-"+v for v in ("2.8.1","2.33.0","3.42.1","3.55.1")}
    decisions={k:k in GOOD for k in after if not k.startswith(("aggregate-", "single-"))}
    decisions.update({"pages-split-eight":True,"pages-split-nine":False})
    for name, row in data["sdk"].items():
        assert row==dict(version=name[7:],gets=62,decisions=decisions)
    logs=data["logs"]
    assert not logs["generation"] and "warning:" not in logs["build"]
    assert logs["after"].endswith("matrix 62 802 17 differences {}\n")
    for suite,count in (("chat_audio",9),("history_association",22),("stored_history",14),("policy",30)):
        assert f"Ran {count} tests" in logs[suite] and logs[suite].strip().endswith("OK")


def main():
    build=read("probe-build.json")
    source=read("../serve-dense-chat-page-20261217/native.json")
    linked=read("../serve-storage-guard-release-20261216/primary-linked.json")
    assert build["inputs"]==1156 and build["source_manifest"]==source["source_manifest"]
    assert len(build["linked"])==14
    for lib, sha in build["linked"].items():
        assert sha==(source["server"] if lib=="libq4t_server.a" else linked["libraries"][lib])
    assert build["test_sources"]=={"probe.cpp":hashlib.sha256((HERE/"probe.cpp").read_bytes()).hexdigest()}
    frozen={key:hashlib.sha256(json.dumps(body,separators=(",",":")).encode()).hexdigest()
            for key,body in inputs()}
    data=json.loads(gzip.decompress((HERE/"observations.json.gz").read_bytes()))
    check(data,frozen)
    for path in (("after","split-nine","checks","ref-preflight"),
                 ("before","nine","checks","vision"),("after","one-pad","checks","stored"),
                 ("after","eight-plus-eight","checks","application-original"),
                 ("after","aggregate-26214401","native"),("after","mp3-mpeg","input"),
                 ("sdk","python-3.55.1","decisions","pages-split-nine"),
                 ("sdk","python-2.8.1","gets")):
        changed=node=deepcopy(data)
        for key in path[:-1]:
            node=node[key]
        assert path[-1] in node
        node[path[-1]]="changed"
        try:
            check(changed,frozen)
        except AssertionError:
            continue
        raise AssertionError(path)
    print("PASS 62 native cases, 802 companion comparisons, 517 false accepts fixed, 248 SDK GETs, 75 tests, 8 mutations")


if __name__=="__main__":
    main()
