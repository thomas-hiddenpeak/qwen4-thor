"""Check every route, the archived SDK data and the pre-implementation native result."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
V = runpy.run_path(str(HERE/'collect.py'))


def readback():
    new, old = [json.loads((path/'readback.json').read_bytes()) for path in (HERE,V['PRIOR'])]
    assert new['previous_archive_sha256'] == old['final_archive_sha256'] != new['final_archive_sha256']
    assert len(new['files']) == 8 and new['files'].keys() == old['files'].keys()
    assert sorted(f for f,v in new['files'].items() if old['files'][f]!=v) == new['changed'] == [
        'tools/serve_responses/stream_client.'+ext for ext in ('mjs','py')]
    for path,digest in new['files'].items():
        assert sha256((HERE.parents[2]/path).read_bytes()).hexdigest()==digest


def native_baseline():
    link = json.loads((HERE/'before-link.json').read_bytes())
    base = json.loads((HERE.parent/'serve-mcp-mixed-resume-20261221/after-link.json').read_bytes())
    for key in ('engine','manifest','linked'):
        assert link[key] == base[key]
    assert link['inputs'] == {'probe.cpp':sha256((HERE/'probe.cpp').read_bytes()).hexdigest()}
    queries = [json.loads(s) for s in (HERE/'inputs.jsonl').read_text().splitlines()]
    assert len(queries)==4 and [q['tools'][0]['type'] for q in queries[:3]]==[
        'local_shell','computer','computer_use_preview']
    assert [t['type'] for t in queries[3]['input']] == ['computer_call','computer_call_output']
    rows = (HERE/'prior.txt').read_text().splitlines()
    assert len(rows)==16 and rows[:3]==['OK {"type":"function","function":{"name":"q4t_builtin_local_shell"}} 1']*3
    assert rows[3]==rows[7]==rows[11]=='INPUT 1'
    assert rows[4:7]==rows[8:11]==['tools[0] Responses input requires client-scoped resolution']*3
    assert rows[12:15]==['OK "auto" 0']*3 and rows[15]=='input[0] Responses input requires client-scoped resolution'


def expected(name,case,old,python):
    mode = case['mode']
    # The previous reader treated this as a supplemental item. It rejected
    # full event pairs but could accept a suffix with a matching done item.
    if old:
        valid = mode in ('get','key-json') or (mode=='numeric' and not name.startswith('stream-'))
    else:
        valid = case['valid']
    reads = [mode not in ('get','key-json')]
    if mode=='lookup' and not old and (valid or name.startswith(('undeclared/','stream-','identity/','echo-'))):
        reads.append(False)
    terminal = mode in ('stream','numeric') and valid
    pos = 1 if mode in ('lookup','stream') else case['after']
    state = 'tool' if valid else 'rejected'
    if not old and python and not valid and name.startswith('echo-') and mode=='key-json':
        state = 'rejected-before-id'
    return [reads,state,terminal,case['last'] if terminal else pos]


def check():
    readback()
    native_baseline()
    data = json.loads(gzip.decompress((HERE/'observed.json.gz').read_bytes()))
    previous = json.loads(gzip.decompress((V['PRIOR']/'observed.json.gz').read_bytes()))
    assert previous['new/read']==data['new/regression']
    cases = V['V']['cases']()
    assert len(cases)==372
    for phase in ('old','new'):
        reads = data[phase+'/read']
        assert set(reads)==set(V['TAGS'])
        count = Counter()
        for tag,row in reads.items():
            modes = ('sync','asynchronous') if tag.startswith('python-') else ('node',)
            assert row.keys()=={'tag',*modes} and row['tag']==tag
            for mode in modes:
                trace = row[mode]
                assert trace.keys()==cases.keys()
                for key,case in cases.items():
                    wanted = expected(key,case,phase=='old',mode!='node')
                    assert trace[key]==wanted,(phase,tag,mode,key,trace[key],wanted)
                    count[('accepted' if case['valid'] else 'missed') if wanted[1]=='tool'
                          else ('blocked' if not case['valid'] else 'false_rejection')] += 1
        assert count == (dict(accepted=580,missed=1200,blocked=1520,false_rejection=420) if phase=='old'
                         else dict(accepted=1000,blocked=2720)), count
        print(phase,dict(count))
    print('8280 prior results unchanged. Native computer support remains open.')


if __name__=='__main__':
    check()
