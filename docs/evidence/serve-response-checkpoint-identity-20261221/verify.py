"""Verify recorded comparisons from the repository root, without SDKs or network."""
import gzip
import json
from pathlib import Path
import sys

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
import scenarios


def recorded(folder, stem):
    return json.loads(gzip.decompress((folder/(stem+".json.gz")).read_bytes()))


def read(name):
    if len(sys.argv)>1 and name!="first/sdk":
        return json.loads((Path(sys.argv[1])/(name+".json")).read_bytes())
    return recorded(here,name.replace("/","-"))


old,new=read("old-sdk"),read("new-sdk")
assert old["legacy"] is None and old["cross"]==new["legacy"]
assert old["cross"].keys()==new["cross"].keys()==scenarios.vectors().keys()
assert len(new["cross"])==12
assert read("live-old")["cross"]==old["cross"]
assert new==read("live-new")
for label,(version,length,digest) in new["cross"].items():
    assert length<=512 and len(bytes.fromhex(digest))==32
    if label in ("sparse","prompt-only"):
        assert new["cross"][label]==old["cross"][label]
    else:
        assert version=="q4t_rc3"
assert len({v[2] for v in new["cross"].values()})==12

sdks={"python-2.8.1","python-2.33.0","python-3.42.1","python-3.55.1","node-6.34.0","node-7.47.0"}
rows=dict(scenarios.rows())
assert len(rows)==144
for side,expected in (("old-sdk",(240,300,0)),("live-old",(240,600,0)),("first/sdk",(192,1200,48)),
                      ("new-sdk",(240,1200,0)),("live-new",(240,1200,0))):
    data=read(side)["sdk"]
    assert data.keys()==sdks
    valid=blocked=missed=0
    for tag,suites in data.items():
        assert suites.keys()==({"node"} if tag.startswith("node-") else {"sync","asynchronous"})
        for suite,cases in suites.items():
            assert cases.keys()==rows.keys()
            for name,row in rows.items():
                action=row["action"]
                refused=not row["valid"] and (
                    side not in ("live-old","old-sdk") or "/terminal/" in name
                    or (side=="live-old" and action=="replay"))
                false_positive=side=="first/sdk" and row["valid"] and tag.startswith("node-")
                state=("Response context differs from request" if false_positive else
                       "Replay changed response identity" if refused else "delivered")
                advanced=state=="delivered" and action=="resume"
                assert cases[name]==[[action],state,30 if advanced else 2,advanced,not advanced],(side,tag,name)
                valid+=row["valid"] and not false_positive
                blocked+=refused
                missed+=false_positive
    assert (valid,blocked,missed)==expected

slim=dict(scenarios.unsequenced())
assert len(slim)==16
for side in ("slim-submitted","slim-new"):
    values=read(side)["sdk"]
    assert values.keys()==sdks
    for tag,suites in values.items():
        assert suites.keys()==new["sdk"][tag].keys()
        for cases in suites.values():
            assert cases.keys()==slim.keys()
            for name,row in slim.items():
                refused=side=="slim-new" and not row["valid"]
                state="Replay changed response identity" if refused else "delivered"
                calls=[] if refused and "/progress/" in name else ["lookup"]
                assert cases[name]==[calls,state],(side,tag,name)
previous=here.parent/"serve-prompt-checkpoint-20261221"
for key in ("new","review-new"):
    prior=recorded(previous,key)
    current=read("repeat/"+key)
    assert prior["sdk"]==current["sdk"]
    if key=="new":
        assert current["legacy"]==prior["cross"]
assert json.loads((here/"units.json").read_bytes())=={
    "python":{"exit_code":0,"tests":379},"node":{"exit_code":0,"tests":370}}
print("12 checkpoint pairs, 1440 restored + 1440 live per archive, 1500 prior controls, 160 unnumbered pairs, 749 unit tests")
