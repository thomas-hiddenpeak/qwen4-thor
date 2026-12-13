"""Verify the Thor timer withdrawal, live process continuity and the unchanged deployment."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REG = HERE.parent/'serve-integrated-recovery-release-20261213'
REFERENCE = HERE.parent/'serve-response-idle-20261213/result.json'
DEVICE = HERE/'device.json'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def originals():
    with tarfile.open(HERE/'host-runs.tar.gz') as archive:
        return {m.name: archive.extractfile(m).read() for m in archive if m.isfile()}


def verify_runs(raw):
    roles = read(REG/'registration/packages.json')
    assert json.loads(raw['protected-before.json']) == read(REFERENCE)['protected']
    previous = []
    for key, role in roles.items():
        manifest = raw['registered/' + key + '.json']
        assert digest(manifest) == role['manifest_sha256']
        files = json.loads(manifest)['files']
        previous.append(files['source/tools/serve_recovery/host_systemd.py'])
        assert files['bin/q4t-guardian'] == read(HERE/'continuity.json')['guardian_sha256']
    assert previous[0] == previous[1] == 'a96063e872082648838bb08d47340dfcee18828371d61e65354314e789755e38'
    names = set()
    for key, data in raw.items():
        if not key.startswith(('final-live/', 'final-baseline/')):
            continue
        rows = json.loads(data)
        unit_names = rows[0]['units']
        assert len(unit_names) == 2 and not names.intersection(unit_names)
        names.update(unit_names)
        assert rows[0]['model_gpu_starts'] == 0
        assert rows[-1] == dict(event='cleaned', owned_units_absent=True, resources_removed=True,
                                existing_host_services_changed=False)
        if key.startswith('final-baseline/'):
            row = rows[1]
            assert row['pending'] == 'removing' and row['native_removal_blocked']
            assert row['source_cli'] == dict(removed=True, model_actions=False, history_retained=True)
            assert row['unchanged_state_files'] == 14
            failure = row['failed']
            if row['case'] == 'lost-final-receipt':
                assert row['timer']['LoadState'] == 'not-found' and failure['exit'] == 5
                assert failure['arguments'] == ['stop', unit_names[1]]
            else:
                assert row['case'] == 'missing-active-fragment' and row['timer']['ActiveState'] == 'active'
                assert failure['arguments'] == ['--runtime', 'disable', unit_names[1]] and failure['exit'] == 1
        elif 'removal_retries' in key:
            row = rows[1]
            assert row['event'] == 'removal_resumed' and row['revisions'][1] == row['revisions'][0] + 1
            assert all(v['LoadState'] == 'not-found' for v in row['absent'])
            assert row['native_reason'] == 'operator_stopped' and row['unchanged_state_files'] == 14
        elif 'active_timer_and' in key:
            row = rows[1]
            assert row['event'] == 'cached_timer_removed' and row['before']['ActiveState'] == 'active'
            assert row['after']['ActiveState'] == 'inactive' and row['after']['LoadState'] == 'not-found'
            assert row['native_reason'] == 'operator_stopped' and row['unchanged_state_files'] == 14
        else:
            assert any(r['event'] == 'disabled_trigger_declined' and r['core_json_unchanged'] for r in rows)
    live = read(HERE/'continuity.json')
    assert live['before'] == live['after'] and live['before']['business_ready']
    assert live['before']['model_generation'] == live['outer_attempts'] == 1
    identities = live['before']['roles']
    assert set(identities) == {'outer', 'guardian', 'controller', 'gateway', 'model'}
    assert len({pid for pid, ticks in identities.values() if ticks > 0 and pid > 1}) == 5
    assert live['public_removal']['removed'] and not live['public_removal']['model_actions']
    assert live['timer_invocation']['ExecMainStatus'] == '0' and live['operator_stop_cleanup']
    names.update((live['service'], live['timer']))
    assert len(names) == 12
    for data, count in ((raw['owning-fixtures.log'], 10), (raw['gate.log'], 17),
                        ((HERE/'test_host_systemd.log').read_bytes(), 19),
                        ((HERE/'test_host_systemd_live.log').read_bytes(), 3)):
        assert re.search(rb'^Ran ' + str(count).encode() + rb' tests in .*\n\s*OK\s*\Z', data, re.M)
    assert b'FAILED (failures=10, errors=1)' in raw['before-fixture-composition.log']
    return sorted(names)


def capture(build, names):
    sys.path.insert(0, str(ROOT))
    from tools.serve_audit.refresh_release_handoff import verify_registration
    pub = read(REG/'issued.json')['publication']
    verify_registration(build, pub)
    ledger = read(build/'service-native-state/ledger.json')['state']
    protected = {str(p.relative_to(build)): digest(p.read_bytes())
                 for p in (build/'service-native-state').rglob('*') if p.is_file() and
                 (p.name == 'ledger.json' or p.relative_to(build/'service-native-state').parts[0].startswith(
                     ('client-', 'outer-recovery')))}
    observations = {}
    for name in names:
        assert re.fullmatch(r'q4t-host-[a-f0-9-]+\.(service|timer)', name)
        cmd = ['systemctl', '--system', '--no-pager', 'show', name, '--property=LoadState,ActiveState']
        row = dict(line.split('=', 1) for line in subprocess.check_output(cmd, text=True, timeout=5).splitlines())
        assert all(not os.path.lexists(root/relative) for root in
                   (Path('/etc/systemd/system'), Path('/run/systemd/system'))
                   for relative in (name, 'timers.target.wants/' + name))
        observations[name] = row
    return dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
                kernel=platform.release(), observed=datetime.now(timezone.utc).isoformat(), registered=pub['publication_revision'],
                desired=ledger['desired'], active=ledger['active'], protected=protected, withdrawn=observations)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--observe-build', type=Path, help='read the actual registration and temporary unit status')
    args = parser.parse_args()
    units = verify_runs(originals())
    device = capture(args.observe_build.resolve(), units) if args.observe_build else read(DEVICE)
    assert device['registered'] == 776 and device['desired'] == 'STOPPED' and not any(device['active'].values())
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    assert device['protected'] == read(REFERENCE)['protected'] and len(device['protected']) == 13
    assert sorted(device['withdrawn']) == units
    assert all(v == {'LoadState': 'not-found', 'ActiveState': 'inactive'} for v in device['withdrawn'].values())
    if args.observe_build:
        DEVICE.write_text(json.dumps(device, indent=2) + '\n')
    print('Two rev776 failures; 12 withdrawn test units; native process identities and registered rev776 verified.')
