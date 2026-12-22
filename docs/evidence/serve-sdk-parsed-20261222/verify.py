"""Audit every SDK observation without importing an SDK or starting a server."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
ANSWERS = ('original','commentary','prose')
WITHHELD = ('declined','refusal','truncated','failed')
RECEIPTS = ('result','partial','caller')
REGULAR = (*ANSWERS,*WITHHELD,*RECEIPTS,'string','fraction','duplicate','different','extra-program')
STREAM = ('eof','after-terminal','mismatch','failed-program','truncated-program')
LOOKUP = ('recover','moved','stale','changed-work','changed-call','failed-get','drop')


def decision(tag, rule, mode):
    if rule=='prose' and mode in ('parse','stream') and tag.startswith('python-2.'):
        return 'sdk:ValidationError'
    if rule=='prose' and mode=='parse' and tag.startswith('node-6.'):
        return 'sdk:SyntaxError'
    if rule=='after-terminal' and mode=='stream' and tag.startswith('node-7.'):
        return 'sdk:Error'
    if rule=='drop':
        return 'disconnect:'+dict(python2='ReadError',python3='APIConnectionError',
                                  node6='Error',node7='Error')[tag.split('.')[0].replace('-','')]
    if rule in (*ANSWERS,'recover'):
        return 'delivered'
    if rule in WITHHELD:
        return 'withheld'
    if rule in RECEIPTS:
        return 'program-conflict'
    if rule in ('string','fraction'):
        return 'Structured response fields differ from request'
    if rule in ('failed-program','truncated-program','changed-work','changed-call','failed-get'):
        return 'Tool snapshot differs from terminal'
    return {'different':'answer-conflict','duplicate':'Invalid structured response JSON',
            'extra-program':'Native tool call budget exceeded','moved':'Invalid terminal response identity',
            'stale':'Stream differs from message text','mismatch':'Stream differs from message text',
            'eof':'Stream ended before a terminal response','after-terminal':'Event after terminal response'}[rule]


def expected(tag, rule, mode):
    py2 = tag.startswith('python-2.')
    node6 = tag.startswith('node-6.')
    node7 = tag.startswith('node-7.')
    stream = mode in ('events','stream')
    outcome = decision(tag,rule,mode)
    closed = stream and outcome in ('delivered','withheld','answer-conflict','program-conflict') and rule!='recover'
    if closed:
        n = 16 if rule in ('prose','commentary','declined') else 10 if rule in ('different','refusal') else 17
    else:
        n = 1 if stream else None
    warned = py2 and (mode=='stream' or mode=='parse' and rule!='prose')
    gets = int(rule in LOOKUP and rule!='drop')
    # finalResponse is only called once the reader has verified the terminal.
    raw = None
    if (mode=='parse' and not outcome.startswith('sdk:')) or (mode=='stream' and closed):
        state = {'truncated':'incomplete','failed':'failed'}.get(rule,'completed')
        if mode=='stream' and state!='completed' and not (node6 or node7):
            raw = 'RuntimeError'
        elif mode=='stream' and node6:
            raw = ['completed' if state=='completed' else 'in_progress',None]
        else:
            revision = 792
            if rule=='refusal' or (state!='completed' and node7):
                revision = None
            elif rule=='different' or (rule=='commentary' and (py2 or node6)):
                revision = 700
            elif rule=='string' and (node6 or node7):
                revision = '792'
            raw = [state,revision]
    return [raw,outcome,closed,n,warned,gets]


def verify(observations):
    payload = runpy.run_path(str(HERE/'cases.py'))['fixtures'](HERE.parent)
    assert sha256(json.dumps(payload).encode()).hexdigest() == (
        '65c89abee2c00ba7489ebb081a298ac428bc85061890bcaad5f4f7a14380b497')
    assert set(payload['plan']) == set(REGULAR+STREAM+LOOKUP)
    archive = HERE.parent/'serve-cancel-tools-20261222/readback.json'
    assert json.loads(archive.read_bytes())['final_archive_sha256'] == (
        'd9892c68e1e0bccdfd7bc0e7025f8913b25aa2aa31775495302dd7e2e32aaafd')
    recorded = json.loads(gzip.decompress(observations.read_bytes()))
    assert set(recorded) == set(TAGS)
    results = Counter()
    for tag,data in recorded.items():
        variants = ('node',) if tag.startswith('node-') else ('sync','asynchronous')
        assert data['tag']==tag and set(data)=={'tag',*variants}
        targets = {}
        for rule in REGULAR+STREAM+LOOKUP:
            modes = ('events',) if rule in LOOKUP else ('stream','events') if rule in STREAM else (
                'parse','stream','json','events')
            for mode in modes:
                targets[rule+'/'+mode] = expected(tag,rule,mode)
        for variant in variants:
            rows = data[variant]
            assert set(rows)==set(targets) and len(rows)==77
            for key,row in rows.items():
                assert json.dumps(row)==json.dumps(targets[key]),(tag,variant,key,row,targets[key])
                results['cases'] += 1
                results['delivered'] += int(row[1]=='delivered')
                results['GET'] += row[-1]
                results['cursor_closed'] += int(row[2])
    assert results == dict(cases=770,delivered=121,GET=60,cursor_closed=216)
    print(dict(results))


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    verify(Path(sys.argv[1]) if len(sys.argv)>1 else HERE/'observations.json.gz')
