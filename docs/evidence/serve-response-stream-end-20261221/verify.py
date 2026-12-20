"""Test the end of a Responses transport on top of a real stored response."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
OLD = HERE.parent/'serve-sse-wire-20261220'
prior = runpy.run_path(str(OLD/'verify.py'))
TAGS = prior['TAGS']
baseline = prior['CASES']


def fixtures():
    cases = []
    for case in baseline['rows']:
        if not case['name'].endswith('/original'):
            continue
        raw = case['raw']
        assert raw.endswith('\r\n\r\n') and '[DONE]' not in raw
        head, last = raw[:-4].rsplit('\r\n\r\n',1)
        marker = 'data: [DONE]\r\n\r\n'
        beat = ': heartbeat\r\n\r\nretry: 30\r\n\r\n'
        error = 'event: error\r\ndata: {"type":"error","code":"server_error","message":"late"}\r\n\r\n'
        def add(label, tail, result='protocol', split=0, body=raw):
            pos = 9 if result == 'ok' else 1
            cases.append(dict(case,name=case['name'].split('/')[0]+'/'+label,raw=body+tail,
                              split=split,result=result,seq=pos if case['action']=='resume' else None))
        add('native','','ok')
        add('normal',marker,'ok')
        add('control','event: message\r\n'+marker+beat,'ok',7)
        add('literal',': [DONE]\r\n\r\n'+marker+': pong\r\n','ok',1)
        add('late-error',marker+error)
        add('split-error',marker+beat+error,split=1)
        add('late-terminal',marker+last+'\r\n\r\n',split=len(raw+marker))
        add('double',marker+marker)
        add('bad-frame',marker+'data: {}\r\n')
        add('data-after',marker+'data: nope\r\n\r\n')
        add('lost',marker,'disconnect')
        add('early',marker+last+'\r\n\r\n',body=head+'\r\n\r\n')
    return dict(rows=cases,capabilities=baseline['capabilities'])


def collect(root,sdk,sample):
    payload = json.dumps(sample).encode()
    def run(tag):
        cmd = ([sdk[tag], '-IB', OLD/'read.py', root] if tag.startswith('python-')
               else ['node', OLD/'read.mjs', root, sdk[tag]])
        return json.loads(subprocess.check_output(cmd,input=payload,timeout=65))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS, pool.map(run,TAGS),strict=True))


def receipts():
    prev = json.loads((HERE.parent/'serve-chat-media-fields-20261220/readback.json').read_bytes())
    now = json.loads((HERE/'readback.json').read_bytes())
    assert prev['final_archive_sha256'] == now['previous_archive_sha256'] != now['final_archive_sha256']
    assert prev['files'].keys() == now['files'].keys() and len(now['files']) == 8
    assert sorted(k for k, v in now['files'].items() if prev['files'][k] != v) == now['changed'] == [
        'tools/serve_responses/stream_client.' + ext for ext in ('mjs', 'py')]
    return dict(old=prev,new=now)


def pair(sdk, folder):
    for branch, proof in receipts().items():
        for name,digest in proof['files'].items():
            assert sha256((folder/branch/name).read_bytes()).hexdigest() == digest
            if branch == 'new':
                assert sha256((HERE.parents[2]/name).read_bytes()).hexdigest() == digest
    data = {v:collect(folder/v, sdk, fixtures()) for v in ('old','new')}
    # Compare with the established recovery suite. The one intentional
    # transport change is that a valid final marker must be followed to EOF.
    data['controls'] = collect(folder/'new', sdk, baseline)
    return data


def regression(controls):
    assert set(controls) == set(TAGS)
    recorded = json.load(gzip.open(OLD/'observed.json.gz'))
    n, changed = 0, 0
    for tag, report in controls.items():
        expected = recorded[tag]['new']
        assert report.keys() == expected.keys() and report['version'] == expected['version']
        for mode in report.keys() - {'version'}:
            assert report[mode].keys() == expected[mode].keys()
            for name, current in report[mode].items():
                old = expected[mode][name]
                if name.endswith('/done') and current != old:
                    assert current[:-1] == old[:-1] and old[-1] == ['closed']
                    assert current[-1] == (['eof'] if tag.startswith('node-') else ['eof','closed'])
                    changed += 1
                else:
                    assert current == old, (tag,mode,name)
                n += 1
    print('Previous suite', n, 'now read to EOF', changed)
    assert (n,changed) == (1160,28)


def project():
    results = json.loads((HERE/'project.json').read_bytes())
    assert set(results) == set(TAGS[:4])
    for tag, record in results.items():
        assert record['version'] == tag.split('-')[1]
        for version in ('old','new'):
            want = []
            for mode in (False,True):
                for beta in (False,True):
                    for fault in (False,True):
                        accepted = version == 'old' or not fault
                        want.append(dict(asynchronous=mode,beta=beta,fault=fault,
                                         first='completed' if accepted else 'lookup_invalid',
                                         final_at_first=accepted,methods=['POST','POST']+([] if accepted else ['GET']),
                                         reads=1,revision=792))
            assert record[version] == want, (tag,version)
    node = json.loads((HERE/'node.json').read_bytes())
    assert set(node) == {tag[5:] for tag in TAGS[-2:]}
    for version, lines in node.items():
        assert 'ℹ pass 2' in lines and 'ℹ fail 0' in lines
        for beta in ('true','false'):
            assert sum(s.startswith('✔ structured answer with a late error requires a single GET, beta='+beta+' ')
                       for s in lines) == 1
    print('Project lookup: 32 Python pairs, 4 Node cases')


def verify(data):
    receipts()
    cases = fixtures()['rows']
    assert len(cases) == len({r['name'] for r in cases}) == 48
    assert set(data) == {'old','new','controls'} and set(data['old']) == set(data['new']) == set(TAGS)
    regression(data['controls'])
    counts = Counter()
    for tag in TAGS:
        old,new = data['old'][tag],data['new'][tag]
        python = tag.startswith('python-')
        modes = ['sync','async_'] if python else ['async_']
        assert old.keys() == new.keys() == {'version', *modes}
        assert old['version'] == new['version'] == tag.split('-')[1]
        for mode in modes:
            assert old[mode].keys() == new[mode].keys() == {c['name'] for c in cases}
            for case in cases:
                name = case['name']
                before, after = old[mode][name],new[mode][name]
                assert before[0] == after[0] == prior['expected'](case,after[0][1])
                verdict = case['result']
                actual = verdict
                if verdict == 'disconnect':
                    actual = ('lost' if not python else
                              'ReadError' if tag.startswith('python-2') else 'APIConnectionError')
                assert after[1] == actual, (tag,mode,name,after[1])
                resume = case['action'] == 'resume'
                assert after[2:4] == [case['seq'], verdict == 'ok' if resume else None]
                state = ['closed']
                if verdict != 'protocol' or name.endswith('/bad-frame'):
                    state = ['lost' if verdict == 'disconnect' else 'eof'] + (['closed'] if python else [])
                assert after[4] == state
                if name.endswith('/early') or (tag == 'node-6.34.0' and
                        name.endswith(('/bad-frame','/data-after','/lost'))):
                    assert before[1:4] == after[1:4]
                else:
                    assert before[1:4] == ['ok', 9 if resume else None, True if resume else None]
                counts[before[1] == 'ok',verdict] += 1
    assert counts == {(True,'ok'):160,(True,'protocol'):232,(True,'disconnect'):36,
                      (False,'protocol'):48,(False,'disconnect'):4}
    print('480 paired recovery outcomes',dict(counts))


if __name__ == '__main__':
    target = HERE/'observed.json.gz'
    if len(sys.argv) > 1:
        sdk, folder = Path(sys.argv[1]),Path(sys.argv[2])
        data = pair(json.loads(sdk.read_bytes()),folder)
        with (folder/'paired.json.gz').open('xb') as out:
            out.write(gzip.compress(json.dumps(data,separators=(',',':')).encode(),mtime=0))
    else:
        data = json.load(gzip.open(target))
    verify(data)
    project()
    runpy.run_path(str(HERE/'abort.py'))['verify']()
