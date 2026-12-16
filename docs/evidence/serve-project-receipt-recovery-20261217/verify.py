"""Replay strict lease, private application and six SDK observations without a model."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples

NATIVE = HERE.parent / 'serve-responses-creation-receipt-20261217'
CLIENT = HERE.parent / 'serve-recovery-request-binding-20261217'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216/issued.json'
MODES = {('python-'+v, mode) for v in ('2.8.1','2.33.0','3.42.1','3.55.1')
         for mode in ('sync','async')} | {('node-'+v,'node') for v in ('6.34.0','7.47.0')}


def read(name, where=HERE):
    data = (where / name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def identity(data):
    run = data['after']
    assert run['engine'] == read('native.json', NATIVE)['engine']
    assert run['protocol'] == read('native.json', NATIVE)['protocol']
    assert run['ingress'] == read('ingress.json.gz', NATIVE)['binary']
    archive = read('readback.json', CLIENT)
    assert len(archive['files']) == 8
    assert archive['final_archive_sha256'] == 'dfef7aca686c129b1f97bb959c218895b594d78c6a6b912dac1a0086ee3f6b6f'
    for name, pin in archive['files'].items():
        assert sha256((ROOT/name).read_bytes()).hexdigest() == pin
    pub = json.loads(ISSUED.read_bytes())['publication']
    assert pub['desired'] == 'STOPPED' and pub['primary'] == run['manifest']
    assert pub['engine'] == run['registered_engine'] != run['engine']
    assert run['registered_revision'] == pub['publication_revision'] == 792
    assert 'Ran 9 tests' in (HERE/'unit.log').read_text()
    assert (HERE/'unit.log').read_text().strip().endswith('OK')
    assert len([s for s in (HERE/'rehearse.log').read_text().splitlines() if s.endswith(' pass')]) == 22


def interruption():
    abort = read('aborted.json.gz')
    assert abort['exit']['status'] == 'ENV_ABORT' and abort['exit']['nvml_session']['worker_reaped']
    assert abort['queries'][-1]['status'] == 'TIMEOUT' and len(abort['queries']) == 30
    assert abort['queries'][-1]['api_calls'][-1] == 'compute_v3[0]'
    assert abort['events'][-1]['event'] == 'lease_released'
    assert abort['model_starts'] == 1 and abort['tls_requests'] == 0
    assert all(abort[k] for k in ('creds_removed','removed','protected_stopped','lock_free'))
    assert abort['domain'] != read('thor.json')['cleanup']['after']['domain']


def resources(data):
    lease = read('lease.json')
    thor = read('thor.json')
    assert thor['arch']=='aarch64' and 'Thor' in thor['model']
    assert thor['revision']==792 and thor['registered_state']=='STOPPED'
    assert thor['active_processes_remaining']==0 and thor['lease_released']
    assert thor['credentials_removed'] and thor['policy_removed']
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['compute_backend']=='nvml' and lease['lease_inherited_by_child']
    nvml = lease['nvml_session']
    assert nvml['status']=='OK' and nvml['worker_reaped']
    assert nvml['queries']==nvml['completed_queries']==len(data['queries'])>0
    assert {q['status'] for q in data['queries']}=={'OK'}
    assert {tuple(q['pids']) for q in data['queries']}=={(),(data['after']['pid'],)}
    events=data['events']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert events[-1]['monotonic']-events[0]['monotonic']==thor['seconds']<335
    for side in ('after',):
        cleanup=thor['cleanup'][side]
        assert cleanup['child']==0 and cleanup['removed']
        run=data[side]
        assert run['status']=='PASS' and run['starts']==1 and run['model_exit']==0 and run['ports_free']
        assert run['protected_unchanged'] and len(run['protected'])==13
        rows = [v for v in run['trace'] if ' event=end ' in v]
        assert '[q4t] shutdown complete (0 in-flight remaining)' in run['trace']
        cuda=json.loads(run['trace'][-1].split('] ',1)[1])
        assert cuda['event']=='server_destroyed'
        assert not any(cuda[k] for k in ('charged_bytes','live_bytes','pending_bytes','unknown_bytes'))
        business=run['business']
        assert business['model_pid']==run['pid'] and business['status']=='PASS' and business['mode']==side
        samples=business['observations']
        verify_lease_samples(lease, data['queries'])
        assert len(rows) == 2 and business['ingress_pid'] != business['model_pid']
        for row, turn in zip(rows, ('call','answer')):
            assert 'released=1 outcome=success reason=completed' in row
            assert ' id=' + business['ids'][turn] + ' ' in row
        for s in samples:
            assert s['ready']==200 and s['events']==samples[0]['events'] and s['hard']==24576*2**20
            assert s['headroom']==s['limit']-s['current'] and s['limit']==20480*2**20
            worker=s['objects']
            assert worker['state']=='ready' and worker['workers_started']==1
            assert not (worker['workers_reaped'] or worker['controller_failures'] or worker['controller_recoveries'])
        totals = (0, 0)
        assert samples[0]['label'] == 'baseline'
        assert not samples[0]['prompt'] and not samples[0]['generated']
        for index, turn in enumerate(('call','answer'), 1):
            phase = [s for s in samples if s['label'].startswith(turn+'-original-')]
            assert phase[0]['jobs']['owned'] == 1 and phase[0]['active'] == 1
            assert (phase[0]['prompt'],phase[0]['generated']) == totals
            usage = json.loads(business['wire'][turn+'-detail'])['usage']
            assert usage['input_tokens'] > 0 and usage['output_tokens'] > 0
            totals = (totals[0] + usage['input_tokens'], totals[1] + usage['output_tokens'])
            completed = [s for s in samples if s['label'].startswith(turn+'-recovered-')]
            assert completed
            for s in [phase[-1], *completed, *([samples[-1]] if index==2 else [])]:
                assert (s['prompt'],s['generated']) == totals
                assert s['started'] == s['reaped'] == index and not s['active']
                assert not s['body'] and s['optional'] == samples[0]['optional'] and not s['refused']
                assert not any(s['jobs'][k] for k in ('owned','queued','running','uncertain',
                    'input_bytes','input_reserved_bytes','recovery_pending','recovery_errors'))
        assert samples[-1]['label'].startswith('complete-') and totals == (479,36)


def business(b):
    wire, sdk, apps = b['wire'], b['sdk'], b['applications']
    assert len(b['requests']) == 29 and len(sdk) == 22 and len(apps) == 4
    requests = {v['name']:v for v in b['requests']}
    assert len(requests) == len({x.get('request_id') or x['headers']['x-request-id']
                                 for x in requests.values()}) == 29
    assert len({x['pid'] for x in [*sdk.values(), *apps.values()]}) == 26
    assert set(wire) == set(requests) - set(sdk)
    assert json.loads(wire['capabilities'])['responses']['creation_receipt']['lookup_field']=='q4t_replay_only'
    first = apps['begin']['request']
    assert first == apps['reopen']['request']
    action, replay = apps['dispatch'], apps['resume-answer']
    assert action['executed'] is True and replay['executed'] is False
    assert sum(len(a['reads']) for a in apps.values()) == 1
    path = ISSUED.relative_to(ROOT).as_posix()
    assert action['reads'] == [dict(path=path, start_line=4, line_count=3)]
    revision = json.loads(ISSUED.read_bytes())['publication']['publication_revision']
    assert replay['proof'] == action['proof'] == dict(publication_revision=revision,
        citation=f'[{path}:L4-L6]', sha256=sha256(ISSUED.read_bytes()).hexdigest())
    answer = action['request']
    assert answer == replay['request'] and answer['key'] != first['key']
    assert set(b['ids']) == {'call','answer'} and len(set(b['ids'].values())) == 2
    call, = json.loads(wire['call-detail'])['output']
    assert call['type']=='function_call' and call['name']=='read_release_record'
    assert call['status']=='completed' and json.loads(call['arguments'])=={}
    assert answer['body']['previous_response_id']==b['ids']['call']
    item, = answer['body']['input']
    assert item['type']=='function_call_output' and item['call_id']==call['call_id']
    assert json.loads(item['output'])==dict(publication_revision=revision)
    assert b['answers']==dict(call=[call['call_id']], answer=str(revision))
    for label, operation, opener in [('call',first,'python-3.55.1'), ('answer',answer,'node-7.47.0')]:
        canonical = json.loads(wire[label+'-detail'])
        assert requests[label+'-detail']['path'] == '/v1/responses/' + canonical['id']
        assert canonical['previous_response_id']==operation['body'].get('previous_response_id')
        assert canonical['status']=='completed' and canonical['id']==b['ids'][label]
        assert canonical['metadata']==operation['body']['metadata']
        assert canonical['store'] is True and canonical['background'] is True
        if label=='answer':
            assert canonical['output'][0]['content'][0]['text']==str(revision)
        modes, closes = set(), []
        for k, entry in sdk.items():
            if not k.startswith(label+'-'):
                continue
            assert requests[k]=={a:v for a,v in entry.items() if a not in ('resource','selected')}
            assert entry['mode']+'-' in k+'-' and entry['key']==operation['key']
            assert entry['path'] in ('responses','responses?beta=true') and entry['method']=='POST'
            assert entry['transport']=='tls' and entry['retry']=='0' and entry['tenant']=='alpha'
            assert entry['status']==200 and entry['request_id'].startswith('req-')
            assert entry['mime'].startswith('text/event-stream' if label=='answer' else 'application/json')
            payload = json.loads(entry['body'])
            if entry['mode']=='abandon':
                closes.append(entry['sdk'])
                assert payload == operation['body'] and 'q4t_replay_only' not in payload
                assert entry['closed_unread'] and 'resource' not in entry and 'selected' not in entry
                continue
            modes.add((entry['sdk'],entry['mode']))
            assert payload==dict(operation['body'],q4t_replay_only=True)
            assert entry['selected']==([call['call_id']] if label=='call' else [])
            for field in ('id','output','status','metadata','model','previous_response_id','store','background'):
                assert entry['resource'].get(field)==canonical[field]
            for field in ('input_tokens','output_tokens','total_tokens'):
                assert entry['resource']['usage'][field]==canonical['usage'][field]
        assert modes==MODES and closes==[opener]
    for label in ('other-client','missing','change','foreign'):
        row=requests[label]
        assert row['tenant']==('beta' if label in ('other-client','foreign') else 'alpha')
        code=json.loads(wire[label])['error']['code']
        if label=='foreign':
            assert row['status']==404 and code=='object_not_found'
            assert row['path']=='/v1/responses/'+b['ids']['answer']
            continue
        assert row['status']==409 and row['headers']['x-should-retry']=='false'
        assert code==('idempotency_key_conflict' if label=='change' else 'stored_write_outcome_unknown')
        assert row['stored']==('absent' if label=='missing' else first['key'])
        body=dict((answer if label=='missing' else first)['body'],q4t_replay_only=True)
        if label=='change':
            body['input']='Changed question'
        assert json.loads(row['body'])==body


def validate(data):
    identity(data)
    resources(data)
    business(data['after']['business'])


def negative_controls(data):
    rejected = 0
    for parts, value in [
            (('queries',0,'status'),'TIMEOUT'), (('after','model_exit'),1),
            (('after','protected_unchanged'),False), (('after','starts'),2),
            (('after','trace',0),'unrelated'),
            (('after','business','observations',-1,'generated'),37),
            (('after','business','observations',1,'active'),0),
            (('after','business','observations',-1,'jobs','owned'),1),
            (('after','business','answers','answer'),'0'),
            (('after','business','applications','dispatch','reads'),[]),
            (('after','business','applications','resume-answer','executed'),True),
            (('after','business','applications','resume-answer','request','key'),'altered'),
            (('after','business','sdk','call-python-3.55.1-abandon','closed_unread'),False),
            (('after','business','sdk','answer-node-7.47.0-abandon','transport'),'fixture'),
            (('after','business','sdk','call-node-7.47.0-node','selected'),[]),
            (('after','business','sdk','answer-python-3.55.1-async','resource','output'),[]),
            (('after','business','requests',-1,'tenant'),'alpha'),
            (('after','business','requests',-2,'status'),200),
            (('after','business','requests',-3,'headers','x-should-retry'),'true')]:
        altered = deepcopy(data)
        node = altered
        for key in parts[:-1]:
            node = node[key]
        assert node[parts[-1]] != value
        node[parts[-1]] = value
        try:
            validate(altered)
        except (ValueError, AssertionError):
            rejected += 1
        else:
            raise RuntimeError(parts)
    return rejected


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Verification requires assertions')
    interruption()
    data = read('observation.json.gz')
    validate(data)
    print('Two unread submissions, 20 receipt lookups, one tool read, revision 792.',
          negative_controls(data), 'alterations rejected.')
