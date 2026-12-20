"""Compare a 401 on each recovery path with the caller's unmodified SDK."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import subprocess
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-appended-discovery-20261220'
BETA = HERE.parent / 'serve-sdk-beta-recovery-20261219'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
RID = '/v1/responses/resp_fixture'


def fixtures():
    marker = dict(header='Idempotency-Key', lookup_field='q4t_replay_only',
                  lookup_value=True, missing_receipt='stored_write_outcome_unknown')
    paths = ['/v1/conversations/{conversation_id}/items', '/v1/chat/completions/{completion_id}']
    receipt = dict(marker, match='same_client_key_target_and_body', post_paths=paths)
    capabilities = dict(application_state=dict(stored_write_receipts=receipt),
                        responses=dict(creation_receipt=dict(marker, requires_store=True,
                                       recovery='retrieve_original_resource_or_stream')))
    rows = []
    for beta in (False, True):
        for action in ('recover', 'stream', 'retrieve', 'resume', 'cancel'):
            body = dict(model='qwen3.8-flash-next', background=True, input='fixture',
                        stream=action in ('stream', 'resume'))
            rows.append(dict(name=('beta-' if beta else '') + action, action=action, beta=beta, body=body))
    rows += [dict(name='append', action='write', body={'items': []},
                  path='/v1/conversations/conv_fixture/items?include=message.output_text.logprobs'),
             dict(name='chat', action='write', body={'metadata': {}}, path='/v1/chat/completions/user_id'),
             dict(name='caller', action='caller')]
    return dict(rows=rows, capabilities=capabilities)


def receipts():
    old, new = [json.loads((p/'readback.json').read_bytes()) for p in (PRIOR, HERE)]
    assert new['previous_archive_sha256'] == old['final_archive_sha256'] != new['final_archive_sha256']
    assert old['files'].keys() == new['files'].keys() and len(new['files']) == 8
    assert sorted(k for k, v in old['files'].items() if new['files'][k] != v) == new['changed'] == [
        'tools/serve_responses/stream_client.' + ext for ext in ('mjs', 'py')]
    return dict(old=old, new=new)


def collect(sdk, directory):
    for name, receipt in receipts().items():
        for source, digest in receipt['files'].items():
            assert sha256((directory/name/source).read_bytes()).hexdigest() == digest
    payload = json.dumps(fixtures()).encode()
    env = {k: v for k, v in os.environ.items() if not k.startswith('OPENAI_')}

    def run(tag):
        rows = {}
        for version in ('old', 'new'):
            root = directory/version
            cmd = ([sdk[tag], '-IB', HERE/'identity.py', root] if tag.startswith('python-')
                   else ['node', HERE/'identity.mjs', root, sdk[tag]])
            run = subprocess.run(cmd, input=payload, env=env, capture_output=True, timeout=60)
            if run.returncode:
                raise RuntimeError(tag, version, run.stderr[-1000:])
            rows[version] = json.loads(run.stdout)
        return tag, rows

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(run, TAGS))

def replay_baseline(sdk, source):
    # Prior fixture also exercises the separately distributed write helpers.
    for key, digest in receipts()['new']['files'].items():
        assert sha256((source/key).read_bytes()).hexdigest() == digest
    for name, digest in json.loads((HERE.parent/'serve-cancellation-readback-20261220/helpers.json')
                                   .read_bytes())['current'].items():
        assert sha256((source/'tools/serve_responses'/name).read_bytes()).hexdigest() == digest
    prior = json.loads(gzip.decompress((BETA/'results.json.gz').read_bytes()))['new']
    payload = json.dumps(runpy.run_path(str(BETA/'cases.py'))['fixtures']()).encode()
    env = {k: v for k, v in os.environ.items() if not k.startswith('OPENAI_')}

    def compare(tag):
        cmd = ([sdk[tag], '-IB', BETA/'python_probe.py', source, 'after'] if tag.startswith('python-')
               else ['node', BETA/'node_probe.mjs', source, 'after', sdk[tag]])
        run = subprocess.run(cmd, input=payload, env=env, capture_output=True, timeout=60)
        if run.returncode:
            raise RuntimeError(tag, run.stderr[-1200:])
        assert json.loads(run.stdout) == prior[tag], tag
        return sum(len(rows) for k, rows in prior[tag].items() if k != 'version')

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sum(pool.map(compare, TAGS)) == 420
    print('420 prior SDK observations unchanged')


def check_request(call, case):
    action = case['action']
    method, target, retry, header, key, body = call
    path = urlsplit(target)
    beta = case.get('beta', False)
    assert not (path.scheme or path.netloc or path.fragment)
    assert method == ('GET' if action in ('retrieve', 'resume', 'caller') else 'POST')
    assert retry == '0' and header == ('responses_multi_agent=v1' if beta else None)
    if action == 'write':
        assert target == case['path']
    else:
        expected = [('beta', 'true')] if beta else []
        if action == 'resume':
            expected += [('stream', 'true'), ('starting_after', '0')]
        assert sorted(parse_qsl(path.query, keep_blank_values=True, strict_parsing=True)) == sorted(expected)
        assert path.path == {'stream': '/v1/responses', 'recover': '/v1/responses',
                             'cancel': RID + '/cancel'}.get(action, RID)
    if action in ('write', 'stream', 'recover'):
        assert key == 'original' and body == dict(case['body'], q4t_replay_only=True)
    else:
        assert key is None and body is None


def verify(results):
    receipts()
    assert set(results) == set(TAGS)
    rows = fixtures()['rows']
    changed = same = native = 0
    for tag in TAGS:
        old, new = results[tag]['old'], results[tag]['new']
        modes = ('sync', 'async_') if tag.startswith('python-') else ('async_',)
        identities = ('key', 'workload') if tag != 'python-2.8.1' else ('key',)
        assert set(old) == set(new) == set(modes)
        for mode in modes:
            assert set(old[mode]) == set(new[mode]) == {a + '/' + c['name'] for a in identities for c in rows}
            for auth in identities:
                for row in rows:
                    name = auth + '/' + row['name']
                    before, after = old[mode][name], new[mode][name]
                    check_request(after[0], row)
                    assert before == [after[0]] * (2 if auth == 'workload' else 1)
                    if row['action'] == 'caller':
                        assert after == before
                        native += 1
                    else:
                        assert len(after) == 1
                        if auth == 'workload':
                            changed += 1
                        else:
                            same += 1
    assert (changed, same, native) == (96, 120, 18)
    print('234 pairs, 96 SDK replays prevented, 120 API key and 18 native caller controls unchanged')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--source', type=Path, default=HERE.parents[2])
    args = parser.parse_args()
    results = json.loads(gzip.decompress((HERE/'observed.json.gz').read_bytes()))
    verify(results)
    if bool(args.sdk) != bool(args.directory):
        parser.error('Pass both --sdk and --directory')
    if args.sdk:
        versions = json.loads(args.sdk.read_bytes())
        assert collect(versions, args.directory.resolve()) == results
        replay_baseline(versions, args.source.resolve())
