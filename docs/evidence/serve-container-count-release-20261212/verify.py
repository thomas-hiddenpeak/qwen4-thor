"""Check the four measured engine/profile combinations and the replayed customer data."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from capacity_actor import frames
from tools.serve_recovery import ledger, profile_live_reuse


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(name):
    return json.loads((HERE / name).read_bytes())


def verify_customer(wire, sdk):
    names = ['file', 'python', 'stored', 'replay', 'foreign', 'container']
    statuses = [200, 200, 200, 200, 404, 200]
    assert set(wire) == set(names)
    assert sdk['endpoint_receipts'] == [
        dict(name=name, http_status=status, sha256=digest(wire[name].encode()))
        for name, status in zip(names, statuses, strict=True)]
    assert all('"domain_secrets"' not in raw for raw in wire.values())
    log = frames(wire['python'].encode())
    assert log == frames(wire['replay'].encode())
    assert [e['sequence_number'] for e in log] == list(range(sdk['events']))
    assert log[-1]['type'] == 'response.completed'
    response = json.loads(wire['stored'])
    assert response == log[-1]['response'] and response['id'] == sdk['id']
    assert json.loads(wire['foreign'])['error']['code'] == 'object_not_found'
    policy = dict(type='allowlist', allowed_domains=['release.test'])
    container = json.loads(wire['container'])
    assert container['id'] == sdk['container'] and container['network_policy'] == policy
    file = json.loads(wire['file'])
    assert file['id'] == sdk['file'] and file['filename'] == 'release.txt'
    tool, = response['tools']
    assert tool['type'] == 'code_interpreter' and tool['container']['network_policy'] == policy
    py, = [item for item in response['output'] if item['type'] == 'code_interpreter_call']
    msg, = [item for item in response['output'] if item['type'] == 'message']
    assert py['status'] == 'completed' and py['id'] == sdk['call_id']
    assert py['container_id'] == container['id']
    answer = ''.join(p['text'] for p in msg['content'] if p['type'] == 'output_text').strip()
    assert py['outputs'][0]['logs'].strip() == answer == sdk['answer'] == sdk['proof']
    assert sdk['replay_matches'] and sdk['stored_tools_private'] and sdk['foreign_status'] == 404


def verify():
    registry = json.loads((ROOT/'tools/serve_audit/inventory.json').read_bytes())['sources_sha256']
    manager = 'tools/serve_recovery/profile_live_reuse.py'
    assert registry[manager] == digest((ROOT/manager).read_bytes())
    scope, device, lease = (read(name) for name in ('scope.json', 'device.json', 'lease.json'))
    assert device['starts'] == device['model_requests'] == 4 and device['public_requests'] == 31
    assert device['previous'] == scope['previous_publication'] == 766
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and lease['nvml_session']['worker_reaped']
    assert digest((HERE / 'lease.json').read_bytes()) == device['lease_sha256']
    files, containers, ids, answers, engines, pids = (set() for _ in range(6))
    with tarfile.open(HERE / 'capacity.wire.tar.gz', 'r:gz') as archive:
        def raw(name):
            item = archive.getmember(name)
            assert item.isfile() and 0 < item.size < 8 * 1024 * 1024
            return archive.extractfile(item).read()
        jobs, plan = (json.loads(raw(n)) for n in ('executions.json', 'plan.json'))
        assert plan['actor_sha256'] == digest((HERE / 'capacity_actor.py').read_bytes())
        assert plan['registered'] == 766 and set(jobs) == {'primary','fallback'}
        count = json.loads(raw('primary/primary/count.http.json'))
        assert [r['status'] for r in count] == [200, 200, 503]
        assert count[0]['body'] == count[1]['body'] and count[0]['body']['input_tokens'] > 0
        assert count[2]['body']['error']['code'] == 'shell_network_policy_unavailable'
        assert count[2]['body']['error']['param'] == 'tools[0].environment'
        assert digest((HERE/'count_http.py').read_bytes()) == plan['count_actor_sha256']
        for role, group in jobs.items():
            material, verified = (read(role + '-' + n + '.json') for n in ('material', 'verification'))
            receipt = profile_live_reuse.CONTAINER_GRANT_PROFILES[
                'q4t-profile-business-v' + ('203' if role == 'primary' else '202')]
            assert receipt['acceptance'] == digest((HERE / (role + '-material.json')).read_bytes())
            assert receipt['reviewed'] == verified['profile_hashes'] and len(set(verified['negative_controls'])) == 48
            assert material['role'] == role and material['frozen'] == scope['native_and_client_commit']
            assert set(group) == {'primary', 'light'} and material['source'] == scope['roles'][role]['source']['source']
            for capacity, execution in group.items():
                name = role + '/' + capacity + '/'
                sdk = json.loads(raw(name + 'sdk.json'))
                wire = json.loads(gzip.decompress(raw(name + 'http.json.gz')))
                verify_customer(wire, sdk)
                observation = material['witnesses'][capacity]
                assert ledger.digest(observation) == receipt['witnesses'][capacity]
                assert observation['customer'] == {k:v for k,v in sdk.items() if k != 'endpoint_receipts'}
                assert observation['customer'] == device['programs'][role][capacity]
                assert execution['engine'] == observation['engine'] == material['engine']
                assert execution['status'] == 'PASS' and execution['model_exit'] == 0
                assert execution['registered_unchanged'] and execution['ports_free']
                assert (execution['starts'], execution['model_requests'], execution['http_calls']) == (1,1,7 + (3 if (role,capacity)==('primary','primary') else 0))
                for filename, key in [('sdk.json','customer_sha256'),('http.json.gz','wire_sha256'),
                                      ('settings.wire','configuration'),('capabilities.wire','capabilities'),
                                      ('process-arguments.json','normalized_arguments')]:
                    assert digest(raw(name + filename)) == execution[key]
                for seen, value in [(files,sdk['file']), (containers,sdk['container']), (ids,sdk['id']),
                                    (answers,sdk['answer']), (pids,execution['pid'])]:
                    assert value not in seen
                    seen.add(value)
                engines.add(execution['engine'])
    assert len(engines) == 2
    print('Verified four distinct Responses, containers and processes, 31 requests including count-only parity and execution denial, and 96 negative controls.')


if __name__ == '__main__':
    verify()
