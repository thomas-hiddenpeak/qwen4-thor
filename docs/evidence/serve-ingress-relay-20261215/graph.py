"""Cross-check the retained Ninja dependencies with the current project include graph."""
from pathlib import Path
import json, re, sys, subprocess, shlex
stage=Path(__file__).resolve().parent
root=stage.parents[1]
native=stage.parent/'serve-observer-mov-release-20261213/primary/source/build/production'
built=json.loads((stage/'native.json').read_bytes())
targets={root/p for p in built['changed'] if p.endswith('.h')}
targets.add(stage/'identity/generated/q4t/server/chat_protocol_identity.h')
cache={}
def edges(p):
    if p not in cache:
        cache[p]=set()
        for name in re.findall(r'^\s*#\s*include\s*"([^"]+)"',p.read_text(errors='ignore'),re.M):
            for base in (p.parent,stage/'identity/generated',root/'include',root/'src',root):
                q=(base/name).resolve()
                if not q.is_relative_to(root) or q.is_relative_to(root/'reference'): continue
                if q.is_file():
                    cache[p].add(q)
                    break
    return cache[p]
def affected(p):
    seen=set()
    stack=[p]
    while stack:
        v=stack.pop()
        if v in targets:return True
        if v in seen:continue
        seen.add(v)
        stack.extend(edges(v))
    return False
objs=set();reached=set()
for t in ('q4t','q4t_ingress'):
    for line in subprocess.check_output(['ninja','-t','commands',t],cwd=native,text=True).splitlines():
        if ' -c ' not in line:continue
        row=shlex.split(line)
        if '-o' not in row:continue
        obj=row[row.index('-o')+1]
        if '.dir/src/' not in obj or not obj.endswith('.o'):continue
        p=root/obj.split('.dir/',1)[1][:-2]
        if not p.is_file():continue
        objs.add(obj)
        if affected(p) or str(p.relative_to(root)) in built["changed"] or p==root/"src/service/ingress_main.cpp":reached.add(obj)
result=dict(checked=len(objs),affected=sorted(reached),missing=sorted(reached-set(built['recompiled'])),additional=sorted(set(built['recompiled'])-reached))
(stage/'graph.json').write_text(json.dumps(result,indent=2)+'\n')
print(len(objs),len(reached),result['missing'][:9],len(result['additional']))
assert not result['missing']
