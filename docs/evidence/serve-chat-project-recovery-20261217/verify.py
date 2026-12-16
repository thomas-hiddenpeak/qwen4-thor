"""Check every write boundary against preserved process traces and Thor data."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECORD = 'docs/evidence/serve-storage-guard-release-20261216/issued.json'


def check(rows, proof):
    events = ['intent','tool-first','claim','read','result','answer-first','final']
    assert set(rows) == set(events) | {'both','lock'}
    assert sum(len(r) for r in rows.values()) == 29
    assert sum(p['exit']==74 for r in rows.values() for p in r) == 10
    empty_call = ['tool-lookup','unknown']
    empty_answer = ['answer-lookup','unknown']
    answer = ['answer-lookup','final',proof]
    call = ['tool-lookup',*events[2:],proof]
    expected = dict(intent=[empty_call,empty_call], claim=[['unresolved'],['unresolved']],
                    read=[['unresolved'],['unresolved']], result=[empty_answer,empty_answer],
                    final=[[proof],[proof]], both=[call[:-2],answer,[proof]],
                    lock=[['busy'],call,[proof]])
    expected['tool-first'] = [call,[proof]]
    expected['answer-first'] = [answer,[proof]]
    for key, rows_for_case in rows.items():
        cut = key if key in events else 'tool-first'
        first,*remaining = rows_for_case
        assert first == dict(action='start',exit=74,events=events[:events.index(cut)+1])
        for i,(actual,want) in enumerate(zip(remaining,expected[key],strict=True)):
            action = 'missing' if key in ('intent','result') else 'resume'
            code = 74 if key=='both' and i==0 else 0
            assert actual == dict(action=action,exit=code,events=want)
        trace = [e for row in rows_for_case for e in row['events']]
        for point in events:
            assert trace.count(point) <= 1


def main():
    thor = json.loads((HERE/'thor.json').read_bytes())
    assert thor['arch']=='aarch64' and 'Thor' in thor['model']
    assert thor['model_starts']==thor['live_requests']==0
    with gzip.open(HERE.parent/'serve-chat-creation-receipt-20261217/observation.json.gz') as f:
        business = json.load(f)['after']['business']
    record = (HERE.parents[2]/RECORD).read_bytes()
    source = business['reads'][0]['source']
    assert sha256(record).hexdigest()==source['sha256']
    assert source['citation']==f'[{RECORD}:L4-L6]'
    assert source['publication_revision']==json.loads(record)['publication']['publication_revision']==792
    assert business['answers']['revision']=='792'
    proof = dict(call_id=business['reads'][0]['call_id'], completion_id=business['ids']['answer'],**source)
    logs = (HERE/'contracts.log').read_text()
    assert 'Ran 15 tests' in logs and logs.count(' ... ok')==15 and logs.strip().endswith('OK')
    rows = thor['scenarios']
    check(rows,proof)
    for key,step,label in [('intent',1,'tool-first'), ('result',1,'answer-first'),
                           ('both',1,'read'), ('both',2,'answer-first'), ('lock',1,'claim'),
                           ('read',1,'read'), ('claim',1,'read'), ('final',1,'answer-lookup'),
                           ('answer-first',2,dict(proof,publication_revision=793))]:
        bad=deepcopy(rows)
        bad[key][step]['events'].append(label)
        try:
            check(bad,proof)
        except AssertionError:
            continue
        raise AssertionError('Unexpected duplicate or changed operation accepted')
    print('PASS 15 local contracts, 9 scenarios, 29 processes, 10 interrupted, 9 mutations.')


if __name__=='__main__':
    main()
