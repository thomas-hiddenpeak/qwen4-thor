"""Check reference binding, archived tool delivery and SDK recovery without inference."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OBS = json.loads(gzip.decompress((HERE/'records.json.gz').read_bytes()))
READ = json.loads((HERE/'readback.json').read_bytes())


def check_sources():
    prior = json.loads((HERE.parent/'serve-chat-argument-budgets-20261216/readback.json').read_bytes())
    assert READ['previous_archive_sha256'] == prior['final_archive_sha256']
    assert READ['verified_against'] == OBS['base']
    assert len(READ['files']) == 8 and len(OBS['changes']) == 10
    assert [k for k,v in READ['files'].items() if prior['files'][k] != v] == READ['changed']
    assert set(READ['changed']) == {'tools/serve_responses/stream_client.'+ext for ext in ('py','mjs','d.mts')}
    assert len(OBS['runtime']) == 18 and not set(READ['changed']).intersection(OBS['runtime'])
    for k, (old, new) in OBS['changes'].items():
        assert old != new and sha256((ROOT/k).read_bytes()).hexdigest() == new
    for k,h in {**READ['files'],**OBS['runtime']}.items():
        assert sha256((ROOT/k).read_bytes()).hexdigest() == h
    raw = json.loads((HERE.parent/'serve-responses-read-memory-20261216/native.json').read_bytes())
    reg = OBS['registry']
    assert reg['test_sources'] == {'binding.cpp':sha256((HERE/'binding.cpp').read_bytes()).hexdigest()}
    assert raw['server'] == reg['linked']['libq4t_server.a'] and reg['inputs'] == raw['sources'] == 1152
    assert reg['changed'] == {k:v[1] for k,v in raw['changed'].items()}
    assert OBS['types'].splitlines() == ['Version 5.9.3','PASS']
    assert all(log['status'] == 0 for log in OBS['tests'].values())
    assert '--check' in OBS['tests']
    for key, size in [('history_association',17),('stored_history',8),('prompt_contract',8),
                      ('stream_client.py',145)]:
        log = OBS['tests']['test_'+key]['log']
        assert f'Ran {size} tests in ' in log and log.strip().endswith('OK')
    log = OBS['tests']['test_stream_client.mjs']['log'].splitlines()
    assert {'# pass 137','# tests 137','# fail 0','# skipped 0'} <= set(log)


def check_references():
    rows = list(map(json.loads, OBS['native'].splitlines()))
    assert len(rows) == 84 and len(OBS['before']) == len(OBS['after']) == 80
    keys = {}
    for request,reply in rows[:4]:
        assert request['action'] == 'register' and reply['ok']
        keys[request['case']] = reply['active']['id']
    assert len(set(keys.values())) == 4
    generator = runpy.run_path(str(HERE/'reference.py'))['requests']
    for index,api,other,count in [(4,'responses','realtime',4),(44,'realtime','responses',2)]:
        expected = generator(api,keys[api+'False'],keys[api+'True'],keys[other+'False'])
        mismatches = failures = accepted = 0
        active = None
        for (name,body),(req,r) in zip(expected,rows[index:index+40],strict=True):
            assert req['body'] == body and req['action'] == api and req['case'] == name
            assert r['ok'] is (r['status'] == 200)
            assert (req.get('scope') == 'client:other') == (name == 'lookup.tenant')
            lookup = name.startswith('lookup.')
            if lookup:
                assert not r['ok']
                assert r['status'] == (404 if name in ('lookup.unknown-id','lookup.tenant',
                                                       'lookup.missing-version') else 400)
                failures += 1
            elif not r['ok']:
                assert r['status'] == 400
            else:
                accepted += 1
            if r['ok'] and 'prompt' in body:
                ref = body['prompt']
                active = dict(ref, version='1') if ref is not None else None
            assert r['active'] == (active if api=='realtime' or r['ok'] and 'prompt' in body else None)
            key = api+'.'+name
            target = [lookup or r['ok']]*count
            assert OBS['after'][key] == target
            if OBS['before'][key] != target:
                assert OBS['before'][key] == [True]*count and not target[0]
                mismatches += 1
        assert (accepted,failures,mismatches) == (8,6,22)


def check_readers():
    assert len(OBS['initial']) == 5 and all(x == {'sse':1,'direct':1} for x in OBS['initial'].values())
    for language in ('python','node'):
        for stage in ('old','new'):
            direct = OBS['direct']['direct-'+stage+'-'+language]
            assert set(direct) == {'valid','different_id','different_version','no_version','missing','variables'}
            for k, record in direct.items():
                value = ['read_project_record'] if k=='valid' or stage=='old' else 'rejected'
                assert record == dict.fromkeys(['direct','stream','lookup'],value)
    rows = runpy.run_path(str(HERE/'replay.py'))['samples'](ROOT)
    assert len(rows) == 12
    for phase, size in [('sdk',120),('restore',30)]:
        record = OBS[phase]
        cases = rows if phase=='sdk' else {k:v for k,v in rows.items() if k.endswith('.version')}
        assert not record['network'] and record['payload'] == sha256(json.dumps(cases).encode()).hexdigest()
        assert set(record['results']) == {'python-2.8.1','python-2.33.0','python-3.42.1',
                                         'python-3.55.1','node-6.34.0','node-7.47.0'}
        count = 0
        for name, group in record['results'].items():
            assert name.endswith('-'+group['version']) and group['cases'].keys() == cases.keys()
            for k, modes in group['cases'].items():
                assert set(modes) == ({'node'} if name.startswith('node-') else {'sync','asynchronous'})
                row = cases[k]
                for r in modes.values():
                    assert r['calls'] == ['POST','GET','GET','GET']
                    assert r['id'] == row['id'] and r['position'] == row['last']
                    assert r['version'] == row['version'] and r['status'] == 'completed'
                    assert r['tools'] == (['read_project_record'] if k.startswith('background-tool.') else [])
                    failure = dict(id=row['id'], position=row['position'], saw_output=False,
                                   exception='ResponseStreamProtocolError')
                    assert r['failures'] == [failure]*2
                    count += 1
        assert count == size


if __name__ == '__main__':
    check_sources()
    check_references()
    check_readers()
    print('80 references, 30 rejected tool receipts, 120 SDK recoveries, 30 restored checkpoints, 315 tests.')
