"""Offline verification of the reviewed Thor observations. No local probes."""
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROLES = ('primary', 'fallback')


def read(path):
    return json.loads(path.read_bytes())


def pin(value):
    return re.fullmatch('[0-9a-f]{64}', value) is not None


def verify(host, runs, catalog):
    release = HERE.parent / 'native-release-pair-20261228'
    service = HERE.parent / 'native-live-proof-20261228'
    images = read(release/'host.json')['images']
    candidates = read(service/'candidates.json')['receipt']
    assert host['manifests'] == {r: candidates[r]['manifest_sha256'] for r in ROLES}
    engines = [images[r]['live_workers']['engine_sha256'] for r in ROLES]
    assert runs['worker_images'] == engines and len(set(engines)) == 2
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    assert host['registered'] == dict(revision=796, desired='STOPPED', files=42,
                                      locks=5, unchanged=True)
    assert host['model_starts'] == host['accepted_skips'] == 0
    assert host['first_media_fixture_skipped'] == 4
    assert not host['managed_accepted'] and not host['deployment_authorized']
    for name, digest in host['inputs'].items():
        assert digest == sha256((HERE/(name+'.txt')).read_bytes()).hexdigest()
    assert host['strace']['archive'] == (
        '41a1f7409e46251b6e66db834456cbda1e4f0bf58c52d015a0130630f6ef0a24')
    assert pin(host['strace']['executable']) and pin(host['test_program'])
    assert len(set(runs['trace_hashes'].values())) == 6
    assert all(pin(x) for x in runs['trace_hashes'].values())
    for role in ROLES:
        assert host['roles'][role] == dict(enabled=True, ready=True, load_attempt=1,
            generation=1, reader_cleanup_pending=False, reload_pending=False, error='')
        assert runs['codec'][role] == {
            '--file-audio-worker': 66834, '--file-legacy-worker': 10405,
            '--file-video-worker': 5155, '--speech-encode-worker': 18249}
    assert runs['counts'] == {'file-audio': 1, 'file-legacy': 1, 'file-video': 1,
        'hosted-python': 71, 'hosted-shell': 28, 'program': 34, 'reader': 1,
        'rtc': 4, 'scanner': 1, 'sip': 4, 'speech-encode': 1, 'tls': 1}
    executions = {
        'work1': {'python3': 1, 'q4t': 266},
        'media2': {'python3': 1, 'dpkg-deb': 1, 'tar': 1, 'gst-plugin-scanner': 3,
                   'ldconfig': 2, 'ldconfig.real': 2, 'q4t-live-webrtc': 8, 'q4t-sip-media': 8}}
    for role in ROLES:
        executions['codec1-'+role] = {'codec-1': 1, 'q4t': 4}
        executions['tls1-'+role] = {'env': 1, 'exe': 1, 'q4t-ingress': 1}
    assert set(executions) == set(runs['trace_hashes'])
    assert runs['executions'] == {
        k: dict(exec_success=v, tar_lookup_misses=14 if k == 'media2' else 0)
        for k, v in executions.items()}
    assert len(runs['rejections']) == 10 and set(runs['rejections']) == {
        'extra-driver', 'extra-interpreter', 'wrong-driver-path', 'wrong-driver-script',
        'preceding-interpreter', 'missing-launcher', 'foreign-thread-work1',
        'foreign-thread-tls1-primary', 'foreign-thread-codec1-primary', 'foreign-thread-media2'}
    assert runs['filtered'] == 274 and runs['redacted_mappings'] == 2
    cases = runs['shell']
    assert len(set(cases['workspaces'])) == 55
    assert len(set(cases['refusals'])) == 22
    assert cases['pressure'] == ['file', 'two_files', 'reuse', 'over_budget', 'new_worker']
    assert set(runs['media']) == set(engines)
    for media in runs['media'].values():
        assert media['absent'] and media['sip'] == 4
        assert [v['codec'] for v in media['rtc']] == ['OPUS', 'PCMU', 'PCMA']
        for row in media['rtc']:
            assert row['inbound_samples'] > 0 and row['outbound_samples'] > 0
            assert row['loopback_ice_candidates'] and row['data_messages'] == 2
            assert row['audio_after_data_channel_close'] and min(row['amplitudes']) > 3000
    groups = runs['groups']
    assert set(groups) == set(runs['counts']) | {'office-threads'}
    assert groups['program'] == groups['hosted-shell']
    assert 'libpython3.12.so.1.0' in groups['hosted-python']
    assert 'libssl.so.3' in groups['tls']
    assert 'libgstnice.so' in groups['scanner'] and runs['scanner'] == 'gst-plugin-scanner'
    assert 'libgstnice.so' in runs['rtc_peer_and_worker_threads']
    assert set(runs['rtc_peer_and_worker_threads']) <= set(groups['scanner'])
    for kind, files in groups.items():
        assert files == sorted(set(files)) and files
        for name in files:
            assert 'python' not in name.lower() or kind == 'hosted-python'
            assert not re.search('libjvm[.]|libjava[.]|libnode[.]|libv8[.]|libruby|libperl|'
                                 'liblua|libmozjs|libjavascriptcore', name, re.I)
    files, packages = catalog['objects'], catalog['packages']
    assert set(files) == set().union(*groups.values()) | {runs['scanner'], 'libnvidia-ml.so.1'}
    assert len(files) == 273 and len(packages) == 172
    assert {row['package'] for row in files.values()} == set(packages)
    assert all(pin(row['sha256']) for row in files.values())
    assert all(pin(p['notice']) and p['source'] and p['version'] for p in packages.values())
    opus = read(HERE.parent/'native-sip-audio-20261227/host.json')['system_opus']
    assert files['libopus.so.0.9.0']['sha256'] == runs['system_opus'] == opus
    assert host['nice'] == dict(installed=False, package='gstreamer1.0-nice:arm64',
        candidate='0.1.21-2build3', add=1, removals=0, upgrades=0, simulated=True,
        archive='1e82a7173412ea0ddfb990de76b94066021c2d15e6ff7a41b106a942b06dbbc4')
    assert runs['installed_nice'] is False
    assert files['libgstnice.so'] == dict(package=host['nice']['package'],
        sha256='a8b993f1273568281e66479f42a247a862b9e05fe2179b895dd60279efa91d42')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Assertions are required')
    verify(*(read(HERE/name) for name in ('host.json', 'probes.json', 'origins.json')))
    print('Both candidates, 274 sandbox observations, 273 file identities. '
          'NICE fixture only. No deployment.')
