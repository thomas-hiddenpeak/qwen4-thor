"""Verify the original HTTP bodies, four capacity witnesses and the two sealed identities."""
import array
import base64
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
from capacity_actor import journal_frames
from tools.serve_recovery import ledger, profile_live_reuse as live


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(name):
    return json.loads((HERE / name).read_bytes())


def check_wire(wire, sdk):
    receipts = sdk['endpoint_receipts']
    assert [r['name'] for r in receipts] == ['container', 'upload', 'live', 'stored', 'replay', 'foreign']
    assert [r['http_status'] for r in receipts] == [200, 200, 200, 200, 200, 404]
    assert all(digest(wire[r['name']].encode()) == r['sha256'] for r in receipts)
    frames = journal_frames(wire['live'].encode())
    assert frames == journal_frames(wire['replay'].encode())
    events = []
    for index, frame in enumerate(frames):
        header, data = frame.split(b'\r\n')
        assert data.startswith(b'data: ')
        event = json.loads(data[6:])
        assert header == ('event: ' + event['type']).encode()
        assert event['sequence_number'] == index
        events.append(event)
    assert len(events) == sdk['events'] and events[-1]['type'] == 'response.completed'
    response = events[-1]['response']
    assert response == json.loads(wire['stored']) and response['id'] == sdk['id']
    assert json.loads(wire['foreign'])['error']['code'] == 'object_not_found'
    container = json.loads(wire['container'])['id']
    assert json.loads(wire['upload'])['path'] == '/mnt/data/proof.txt'
    items = {item['type']: item for item in response['output']}
    call, result = items['shell_call'], items['shell_call_output']
    assert call['call_id'] == result['call_id'] == sdk['call_id']
    assert call['environment'] == {'type': 'container_reference', 'container_id': container}
    assert call['action']['commands'] == ['cat proof.txt']
    assert call['caller'] == result['caller']
    if sdk['capacity'] == 'primary':
        program = items['program']['call_id']
        assert call['caller'] == {'type': 'program', 'caller_id': program}
        assert items['program_output']['call_id'] == program
        assert items['program_output']['result'] == sdk['proof']
    else:
        assert call['caller'] == {'type': 'direct'} and 'program' not in items
    assert result['output'] == [{'stdout': sdk['proof'], 'stderr': '',
                                 'outcome': {'type': 'exit', 'exit_code': 0}}]
    audio = response['q4t_audio']
    def deltas(kind):
        return ''.join(event['delta'] for event in events if event['type'] == kind)
    assert deltas('response.audio.transcript.delta') == audio['transcript'] == sdk['answer'] == sdk['proof']
    assert any(part.get('text') == audio['transcript'] for part in items['message']['content'])
    assert deltas('response.audio.delta') == audio['data']
    pcm = base64.b64decode(audio['data'], validate=True)
    assert digest(pcm) == audio['sha256'] == sdk['pcm_sha256']
    assert len(pcm) == sdk['pcm_bytes'] > 4800
    assert (audio['format'], audio['sample_rate_hz'], audio['channels']) == ('pcm16', 24000, 1)
    samples = array.array('h', pcm)
    if sys.byteorder != 'little':
        samples.byteswap()
    assert min(samples) < -50 and max(samples) > 50
    assert sum(v * v for v in samples) > 30 ** 2 * len(samples)
    types = {event['type'] for event in events}
    assert {'response.shell_call_output_content.delta', 'response.shell_call_output_content.done',
            'response.audio.done', 'response.audio.transcript.done'} <= types


def verify():
    archive = HERE / 'capacity.wire.tar.gz'
    with tarfile.open(archive, 'r:gz') as tar:
        # Read known receipt paths without extracting the archive.
        def data(name):
            return tar.extractfile(name).read()
        def record(name):
            return json.loads(data(name))
        first = gzip.decompress(data('first-attempt/live.wire.gz'))
        replay = gzip.decompress(data('first-attempt/replay.wire.gz'))
        frames = journal_frames(first)
        assert frames == journal_frames(replay) and len(frames) == 36
        assert first.count(b': keep-alive\r\n\r\n') - replay.count(b': keep-alive\r\n\r\n') == 4
        assert len(first) - len(replay) == 64 and read('first-lease.json')['status'] == 'COMMAND_FAILED'
        assert record('first-attempt/execution.json')['status'] == 'INCOMPLETE'
        for mutation in (frames[:-1], frames[::-1], frames + (b': other',),
                         (frames[0] + b' ',) + frames[1:]):
            assert journal_frames(b'\r\n\r\n'.join(mutation) + b'\r\n\r\n') != frames
        try:
            journal_frames(replay[:-1])
        except ValueError:
            pass
        else:
            raise AssertionError('Accepted an incomplete final frame')
        plan, jobs = record('plan.json'), record('executions.json')
        device, lease = read('device.json'), read('lease.json')
        assert device['starts'] == device['model_requests'] == 4 and device['public_requests'] == 28
        assert lease['status'] == 'COMPLETED' and lease['nvml_session']['worker_reaped']
        assert plan['actor_sha256'] == digest((HERE / 'capacity_actor.py').read_bytes())
        packages, schemas = read('packages.json'), read('schema-checks.json')
        assert packages['primary']['binary'] != packages['fallback']['binary']
        migrations = read('migrations.json')
        for role, result in migrations.items():
            assert result['target'] == packages[role]['manifest_sha256'] and result['previous'] == packages[role]['parent']
            assert result['reverse_refused'] and result['automatic_refused'] and result['model_starts'] == 0
            assert result['permit_format'] == 'q4t-profile-migration-permit-v7'
        assert len(plan['protected']) == 20
        pids = set()
        for role in ('primary', 'fallback'):
            lineage = read('scope.json')['roles'][role]
            source = lineage['source']
            bundle = (HERE / (role + '-source.bundle')).read_bytes()
            assert digest(bundle) == source['source_bundle_sha256']
            header, pack = bundle.split(b'\n\n', 1)
            signature, parent, ref = header.decode().splitlines()
            assert signature == '# v2 git bundle' and pack.startswith(b'PACK')
            assert parent.split()[0] == '-' + source['parent']
            assert ref == source['source'] + ' refs/heads/audio-shell-' + role
            assert lineage['configured']['inputs'] == 1139
            assert source['source'] == packages[role]['native_source']
            assert source['registered_manifest'] == packages[role]['parent']
            material = read(role + '-material.json')
            checked = read(role + '-verification.json')
            key = 'q4t-profile-business-v199' if role == 'primary' else 'q4t-profile-business-v198'
            binding = live.AUDIO_SHELL_PROFILES[key]
            assert binding['reviewed'] == checked['profile_hashes'] == packages[role]['profile_sha256']
            assert checked['status'] == 'PASS' and len(set(checked['negative_controls'])) == 46
            assert checked['acceptance'] == binding['acceptance'] == digest((HERE/(role+'-material.json')).read_bytes())
            assert material['ingress'] == binding['ingress'] == packages[role]['ingress_sha256']
            assert material['engine'] == packages[role]['binary'] == plan['programs'][role]['engine']
            assert packages[role]['manifest_sha256'] == schemas[role]['manifest'] and len(schemas[role]['schemas']) == 11
            assert len(packages[role]['shell']['files']) == 7 and packages[role]['reader_count'] == 13
            for capacity in ('primary', 'light'):
                path = role + '/' + capacity + '/'
                witness, job = material['witnesses'][capacity], jobs[role][capacity]
                assert ledger.digest(witness) == binding['witnesses'][capacity]
                assert witness['lease_sha256'] == device['lease_sha256'] == digest((HERE/'lease.json').read_bytes())
                assert job['status'] == 'PASS' and job['model_exit'] == 0 and job['ports_free'] and job['registered_unchanged']
                assert witness['model_pid'] == job['pid'] and job['model_requests'] == 1 and job['http_calls'] == 7
                pids.add(job['pid'])
                for fname, field in [('sdk.json', 'sdk_sha256'), ('http.json.gz', 'wire_sha256'),
                                     ('settings.wire', 'configuration_sha256'), ('capabilities.wire', 'capabilities_sha256'),
                                     ('process-arguments.json', 'normalized_arguments')]:
                    assert digest(data(path + fname)) == witness[field]
                sdk = record(path + 'sdk.json')
                assert {k:v for k,v in sdk.items() if k != 'endpoint_receipts'} == witness['customer'] == device['programs'][role][capacity]
                check_wire(json.loads(gzip.decompress(data(path + 'http.json.gz'))), sdk)
        assert len(pids) == 4


if __name__ == '__main__':
    verify()
    print('Verified four real capacity runs, exact SSE journals, 92 rejected changes and both sealed schemas.')
