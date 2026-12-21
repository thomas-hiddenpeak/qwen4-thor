"""Domain probes for both item readers using the same six SDK transports."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PROBE = HERE.parent / "serve-conversation-item-read-20261221"
PREVIOUS = "5f4b6c953996286852076377111d274e41c32d94"


def items():
    longest = ("A"*63 + ".")*3 + "b"*61
    valid = ["A-a", "a.", "EXAMPLE.org.", "127.0.0.1", "b"*63, longest, longest[:-1]+"."]
    invalid = ["", ".", ".x", "x..y", "x..", "x.-a", "a-.x", "x_a", "x\\a",
               "x\u0085", "x\ufeff", "x\0", "x\n", "x:80", "x/ab", "ä", "a"*64, longest+"."]
    for key in ("allowed_domains", "blocked_domains"):
        for i, host in enumerate(valid + invalid):
            tool = dict(type="web_search", filters={key:[host]})
            item = dict(type="additional_tools", role="developer", id="saved", tools=[tool])
            yield dict(name=key+"/"+str(i), id="conv_fields", item="saved", code=200, include=[],
                       raw=json.dumps(item)), host, host in valid


def collect(paths, source, tags):
    sdk = json.loads(paths.read_bytes())
    payload = json.dumps([row for row, _, _ in items()]).encode()
    def run(tag):
        cmd = ([sdk[tag], "-IB", PROBE/"probe.py", source] if tag.startswith("python-")
               else ["node", PROBE/"probe.mjs", source, sdk[tag]])
        data = json.loads(subprocess.check_output(cmd, input=payload, timeout=60))
        assert data.pop("version") == tag.split("-")[1]
        modes = ["node"] if tag.startswith("node") else ["sync", "async_"]
        assert set(data) == set(modes)
        result = {}
        for mode in modes:
            for auth in (["key"] if tag == "python-2.8.1" else ["key", "workload"]):
                answers = []
                for row, _, _ in items():
                    actual = data[mode].pop(auth+"/"+row["name"])
                    assert actual["trace"] == [["GET","/gateway/v1/conversations/conv_fields/items/saved",[],"0",None]]
                    assert actual["outcome"] in ["reject", json.loads(row["raw"])]
                    answers.append("0" if actual["outcome"] == "reject" else "1")
                result[mode+"/"+auth] = "".join(answers)
            assert not data[mode]
        return result
    with ThreadPoolExecutor(max_workers=3) as pool:
        answers = dict(zip(tags, pool.map(run,tags), strict=True))
    return dict(files={p:hashlib.sha256((source/p).read_bytes()).hexdigest()
                       for p in ("write_client.py", "write_client.mjs")}, results=answers)


def check(tags, pins, paths=None, source=None):
    data = json.loads((HERE / "domains.json").read_bytes())
    assert data["reviewed"] == PREVIOUS
    assert data["after"]["files"] == pins["after"]
    for phase in ("first", "after"):
        assert data[phase]["results"].keys() == set(tags)
        accepted = missed = 0
        for tag, combos in data[phase]["results"].items():
            python = tag.startswith("python-")
            assert set(combos) == {mode+"/"+auth for mode in (["sync","async_"] if python else ["node"])
                                    for auth in (["key"] if tag == "python-2.8.1" else ["key","workload"])}
            for bits in combos.values():
                for bit, (_, host, ok) in zip(bits, items(), strict=True):
                    prior = (host not in ("", "x\n", "x:80", "x/ab", "x\u0085" if python else "x\ufeff"))
                    assert bit == str(int(prior if phase == "first" else ok)), (tag, repr(host), bit)
                    accepted += ok and bit == "1"
                    missed += not ok and bit == "1"
        print("domain", phase, accepted, "valid,", missed, "missed")
    if paths:
        assert collect(paths, source, tags) == data["after"]
