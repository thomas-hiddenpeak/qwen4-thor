"""Replay read-only signed HTTP receipts for the two package transitions."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy
import tarfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-paired-prompt-recovery-20261223'
COMMON = runpy.run_path(str(PRIOR / 'verify.py'))
ISSUED = COMMON['ISSUED']
ORDER = COMMON['ORDER']
answer = COMMON['answer']
PAIR = HERE.parent / 'serve-tool-summary-continuity-20261223/packages.json'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def unpack(name):
    with tarfile.open(HERE / name, 'r:gz') as tf:
        files = {p.name: tf.extractfile(p).read() for p in tf if p.isfile()}
        assert len(files) == len(tf.getmembers())
        return files


def clients(pair):
    previous = read(HERE.parent / 'serve-registered-continuity-20261223/packages.json')
    readers = read(HERE.parent / 'serve-paired-readers-20261223/readers.json')
    assert readers['starts'] == 0
    for role, pkg in pair.items():
        row = readers['roles'][role]
        assert pkg['binary'] != previous[role]['binary']
        assert pkg['engine_manifest_sha256'] != row['engine'] == previous[role]['engine_manifest_sha256']
        assert pkg['manifest_sha256'] != row['manifest'] == previous[role]['manifest_sha256']
        assert len(row['files']) == 18
        assert row['files'] == pkg['client_files'] == previous[role]['client_files']
        assert [row[k]['cases'] for k in ('compact', 'lookup', 'phase')] == [2520, 40, 1270]
        assert row['types'] == {'node-6.34.0': 'pass', 'node-7.47.0': 'pass'}


def replay(files, pair, name, counts):
    plan = json.loads(files[name + '/plan.json'])
    report = json.loads(files[name + '/result.json'])
    assert report['status'] == 'PASS' and len(report['runs']) == plan['maximum_starts'] == 3
    assert len(plan['protected']) == 20 and report['protected'] == plan['protected']
    assert plan['registered'] == 794 and plan['issued_sha256'] == sha(ISSUED.read_bytes())
    assert plan['packages'] == json.loads(files['packages.json']) == pair
    assert sum(counts) <= plan['maximum_public_requests']
    for file, pin in plan['drivers'].items():
        assert pin == sha(files[file])
    pids, samples = COMMON['monitor'](files, name, True)
    assert pids == {r['pid'] for r in report['runs']}
    output = []
    for i, count, row in zip(range(3), counts, report['runs'], strict=True):
        role = ORDER[i]
        pkg = pair[role]
        prefix = f'{name}/{i}-{role}/'
        assert row == json.loads(files[prefix + 'execution.json'])
        assert row['role'] == role and row['profile'] == 'light' and row['starts'] == 1
        assert row['registered_unchanged'] and row['ports_free'] and row['model_exit'] == 0
        assert row['before_allocations']['state'] == 'admitted'
        assert row['engine'] == pkg['binary'] and row['protocol'] == pkg['protocol']
        assert row['manifest'] == pkg['manifest_sha256'] and row['ingress'] == pkg['ingress_sha256']
        assert row['http_calls'] == 1 + row['business']['requests'] == count
        q = row['quota']
        assert q['event'] == 'server_destroyed' and 0 < q['peak_bytes'] <= q['limit_bytes']
        assert not any(q[k] for k in ('charged_bytes', 'live_bytes', 'pending_bytes',
                       'unknown_bytes', 'entries', 'poisoned', 'byte_rejections',
                       'entry_rejections', 'stream_rejections', 'contract_failures',
                       'backend_failures'))
        for key, path in (('capabilities', 'capabilities.wire'),
                          ('configuration', 'settings.wire'), ('wire_sha256', 'wire.json.gz')):
            assert row[key] == sha(files[prefix + path])
        for path in ('capabilities.wire', 'settings.wire'):
            assert json.loads(files[prefix + path])['protocol_source_sha256'] == pkg['protocol']
        raw = gzip.decompress(files[prefix + 'wire.json.gz'])
        assert b'cksec_' not in raw and b'Bearer ' not in raw
        output.append(json.loads(raw))
    print(name, report['status'], sum(counts), 'TLS,', samples, 'NVML')
    return output


def tools(files, pair, trace):
    records = [item['records'] for item in trace]
    assert all(not segment['failures'] for segment in trace)
    for i, role in enumerate(ORDER[:2]):
        current = records[i]
        custom = current['custom']
        mcp = current['mcp']
        closed = json.loads(files[f'tools-01/peer-{i}/closed.json'])
        assert closed['closed'] and closed['calls'] == closed['reads'] == 1
        assert len(trace[i]['peer']['calls']) == 1
        assert mcp['status'] == custom['status'] == 'PASS'
        assert len(mcp['checks']) == 15 and len(custom['checks']) == 16
        assert mcp['reader'] == custom['reader'] == pair[role]['client_files'][
            'tools/serve_responses/stream_client.py']
        assert len(mcp['requests']) == 13 and len(custom['requests']) == 11
        assert mcp['checks']['missing'] == 'previous_response_id'
        assert mcp['checks']['mismatch'] == 'input[1].call_id'
        assert all(mcp['checks'].values()) and all(custom['checks'].values())
        msgs = {r['name']: r['body'] for r in custom['requests']}
        events = msgs['direct']
        safe, observed = custom['safe'], custom['observed']
        assert safe == 1 < observed and events[safe]['type'] == 'response.in_progress'
        assert events[observed]['type'] == 'response.custom_tool_call_input.delta'
        assert events[-1]['type'] == 'response.completed'
        assert msgs['resume'] == events[observed+1:] and msgs['safe-resume'] == events[safe+1:]
        assert msgs['stored']['output'] == events[-1]['response']['output']
        opened = index(records[i+1]['handoff-custom'])
        assert set(opened) == {'stored', 'history', 'saved-answer', 'resume', 'safe-resume'}
        assert all(msgs[name] == row['body'] for name, row in opened.items())
    for i in range(2):
        prior, after = records[i:i+2]
        agent = prior['compact']
        assert len(agent['requests']) == 15 and agent['status'] == 'PASS'
        assert len(agent['checks']) == 17 and all(agent['checks'].values())
        rows = index(agent['requests'])
        assert rows['source-count']['body']['input_tokens'] == 720
        assert rows['window-count']['body']['input_tokens'] == 147
        for k in ('automatic', 'window-reply', 'stored-reply'):
            answer(rows[k]['body'])
        assert rows['changed-user']['status'] == rows['missing-header']['status'] == 400
        assert [x['name'] for x in after['handoff-compact']] == ['window-reply', 'stored-reply']
        for row in after['handoff-compact']:
            answer(row['body'])
        extra = index(prior['tool-summary'])
        assert len(extra) == 18
        refused = extra['explicit-refused']
        assert refused['status'] == 502 and refused['body']['error']['code'] == 'compaction_refused'
        answer(extra['explicit-completed']['body'])
        path = 'serve-compaction-pair-20261223/'
        for tag in ('refused', 'completed'):
            reference = json.loads(files[path + 'historical-1476/' + tag + '/request.json'])
            assert extra['explicit-' + tag]['request'] == reference
        for tag in ('changed-user', 'missing-header'):
            assert extra[tag]['status'] == 400
            assert extra[tag]['body']['error']['type'] == 'invalid_request_error'
        assert not extra['missing-header']['selected']
        ids = []
        for j, kind in enumerate(('function', 'custom_tool')):
            suffix = '-' + str(j)
            for request, case in [('direct', 'compact'), ('automatic', 'automatic')]:
                reference = json.loads(files[path + f'follow/{case}-{kind}-a/request.json'])
                assert extra[request + suffix]['request'] == reference
            assert extra['source' + suffix]['body']['input_tokens'] == (686, 700)[j]
            assert extra['count' + suffix]['body']['input_tokens'] == 147
            direct = extra['direct' + suffix]['body']
            assert [r['type'] for r in direct['output']] == ['message', 'compaction']
            assert direct['output'][-1]['encrypted_content']
            assert extra['answer' + suffix]['request']['input'][:-1] == direct['output']
            for key in ('answer', 'automatic', 'stored'):
                answer(extra[key + suffix]['body'])
            auto = extra['automatic' + suffix]['body']
            assert any(r['type'] == 'compaction' for r in auto['output'])
            assert extra['stored' + suffix]['request']['previous_response_id'] == auto['id']
            page = extra['input' + suffix]['body']
            items = page['data']
            assert len(items) == 5 and not page['has_more'] and items[2]['id'] == 'msg_history'
            assert [r['type'] for r in items[3:]] == [kind + '_call', kind + '_call_output']
            assert items[3]['call_id'] == items[4]['call_id'] == 'ac'
            assert items[3]['name'] == 'read_record'
            ids.append({e['id'] for e in items})
            assert len(ids[-1]) == 5 and all(ids[-1])
        assert ids[0] & ids[1] == {'msg_history'}
        saved = index(prior['retained'])
        assert len(saved) == 8
        for k in ('standard', 'beta'):
            chain = saved[k]['body']['output']
            assert chain[-1]['type'] == 'compaction'
            assert chain[-1]['encrypted_content']
            end = -2 if k == 'beta' else -1
            tool, output = chain[end - 2:end]
            supplied = saved[k]['request']['input']
            start = 3 if k == 'beta' else 1
            assert [tool, output] == supplied[start:start + 2]
            assert tool['type'] == 'custom_tool_call' and tool['call_id'] == output['call_id']
            assert output['type'] == 'custom_tool_call_output'
            assert output['output'][0]['filename'] == 'revision.txt'
            answer(saved[k + '_resume']['body'])
        assert saved['cross_owner']['tenant'] == 'beta'
        assert saved['cross_owner']['body']['error']['code'] == 'invalid_encrypted_content'
        for k in ('orphan', 'duplicate', 'cross_owner', 'public_status'):
            assert saved[k]['status'] == 400
        resumed = index(after['cross-summary'])
        assert set(resumed) == {'standard_resume', 'beta_resume', 'answer-0',
                                'stored-0', 'answer-1', 'stored-1'}
        for k, item in resumed.items():
            for field in ('request', 'selected', 'path', 'tenant'):
                assert item[field] == (saved if k.endswith('_resume') else extra)[k][field]
            answer(item['body'])


def index(log):
    by_name = {row['name']: row for row in log}
    assert len(log) == len(by_name)
    return by_name


def main():
    assert __debug__
    pair = read(PAIR)
    clients(pair)
    files = unpack('tools-01.tar.gz')
    assert files['tools-01/lease/exit.json'] == (HERE / 'lease.json').read_bytes()
    plan = json.loads(files['tools-01/plan.json'])
    assert len(plan['pins']) == 19
    for key, digest in plan['pins'].items():
        data = files[key] if key.startswith('serve-compaction-') else (ROOT / key).read_bytes()
        assert sha(data) == digest
    trace = replay(files, pair, 'tools-01', (66, 79, 14))
    report = json.loads(files['tools-01/result.json'])
    assert report['failures'] == [[], [], []]
    for i, result in enumerate(trace):
        row = report['runs'][i]
        assert not row['business']['failed']
        assert row['business']['generations'] == row['model_requests']
        assert len(result['events']) == row['business']['requests']
        assert sum(' released=1 ' in e for e in result['ends']) == row['model_requests'] == (27, 35, 8)[i]
        assert sum(e['status'] == 502 for e in result['events']) == int(i < 2)
    tools(files, pair, trace)
    files = unpack('prompts-01.tar.gz')
    trace = replay(files, pair, 'prompts-01', (26, 44, 19))
    report = json.loads(files['prompts-01/result.json'])
    assert report['stable_signer'] and report['signer_removed']
    for i, row in enumerate(report['runs']):
        assert row['business']['browser_error'] is None
        assert len(trace[i]['tls']) == row['business']['requests']
        assert row['business']['prompts'] == (21, 33, 12)[i]
        assert row['model_requests'] == row['business']['generations'] == (2, 3, 1)[i]
    COMMON['prompts'](trace)
    COMMON['browser'](trace, 2)


if __name__ == '__main__':
    main()
