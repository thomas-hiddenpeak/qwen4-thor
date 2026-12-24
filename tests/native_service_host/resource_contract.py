"""Compare public v2 bindings and counter parsing without privileges or cgroup I/O."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from selection_contract import BOOT, SERVICE, Compare, uid
from tools.serve_recovery import ledger, resource_install, resource_kernel, resource_launch

if not __debug__:
    raise SystemExit('Enable assertions')


def binding(high=128, maximum=256, tasks=32, directory='/run/q4t-fixture'):
    domain = uid(high)
    selected = resource_kernel.policy(high, maximum, tasks)
    record = dict(format=resource_kernel.FORMAT, domain_id=domain, service_id=SERVICE,
                  boot_id=BOOT, runtime_uid=101, root_identity=[27, 348],
                  children=dict(outer=[27, 349], service=[27, 350]),
                  namespaces=dict(user=[4, 4026531837], cgroup=[4, 4026531835]),
                  root='/sys/fs/cgroup/q4t-resource-'+domain, policy=selected)
    state = dict(format=resource_install.FORMAT, service_id=SERVICE, domain_id=domain,
                 runtime_uid=101, runtime_gid=102, record=record,
                 phase='ready', policy=selected, revision=1024)
    public = resource_install.public_value(resource_install.validate(state))
    return resource_launch.validate(dict(directory=directory, publication=public))


def contracts(c):
    for args in [(), (32, 32, 8), (131072, 131072, 4096), (32, 512, 16, '/run/测试')]:
        value = binding(*args)
        service = value['publication']['record']['policy']['service']
        c.same(dict(digest=ledger.digest(value), high=service['memory_high_bytes'],
                    maximum=service['memory_max_bytes'], tasks=service['pids_max']),
               'resource', value=value)

    def reject_fields(value, path=()):
        for name, child in value.items():
            changed = binding()
            target = changed
            for part in path:
                target = target[part]
            target.pop(name)
            c.reject('resource', value=changed)
            if isinstance(child, dict):
                reject_fields(child, (*path, name))
    reject_fields(binding())
    print('PASS native binding digest, boundary limits and all missing fields')
    for field, data in [
        ('format', 'v1'), ('service_id', uid(4)), ('runtime_uid', 0),
        ('runtime_gid', 2**32-1), ('revision', True), ('phase', 'renewing'),
        ('model_actions', 0), ('model_actions', True), ('device_authorized', True),
        ('admission_enabled', False), ('extra', 0), ('domain_id', uid(6)),
        ('record.boot_id', 'bad'), ('record.format', 'wrong'),
        ('record.root', '/sys/fs/cgroup'), ('record.runtime_uid', 102),
        ('record.root_identity', [1, 0]), ('record.root_identity', [False, 0]),
        ('record.children.outer', [1]), ('record.namespaces.cgroup', [1, '2']),
        ('record.namespaces.user', [1, 2**63]),
        ('record.policy.outer.pids_max', 32), ('record.policy.swap_max_bytes', 1),
        ('record.policy.physical_ram_limit', True), ('record.policy.oom_group', 1),
        ('record.policy.service.pids_max', 4097),
        ('record.policy.service.memory_max_bytes', 127 << 20),
        ('record.policy.service.memory_high_bytes', (32 << 20)+1),
        ('record.policy.service.memory_high_bytes', 0)]:
        value = binding()
        target = value['publication']
        *path, key = field.split('.')
        for part in path:
            target = target[part]
        target[key] = data
        c.reject('resource', value=value)
    for path in ['relative', '/', '/run/../run/foo', '/run/test/', '/run//test',
                 '/run/'+'a'*4096]:
        value = binding()
        value['directory'] = path
        c.reject('resource', value=value)
    print('PASS installation, authority, namespace, policy, identity and path drift')

    for value in ['max 0\n', 'low 0\nhigh 8\nmax 1\noom 1\noom_kill 2\n',
                  'populated 1\nfrozen 0\n', 'max 9223372036854775807\n']:
        c.same(resource_kernel.counters(value), 'counters', value=value)
    for value in ['max 0', 'max -1\n', 'x 0\nx 1\n', 'x 1.0\n', 'x \n',
                  'high 1\n\n', 'high 1 extra\n', 'max 9223372036854775808\n',
                  'max 1\x00\n', 'k'*65+' 2\n',
                  ''.join(f'k{i} 1\n' for i in range(33))]:
        c.reject('counters', value=value)
    print('PASS event and task counters, duplicate, truncation and overflow refusal')
    original = binding()
    current = deepcopy(original)
    current['publication']['record']['boot_id'] = uid(5)
    current['publication']['revision'] += 2
    resource_launch.successor(original, current, uid(5))
    c.same(True, 'resource-successor', value=original, next=current, boot=uid(5))
    for key, val in [('directory', '/run/other'), ('publication.runtime_gid', 303),
                     ('publication.revision', 1024), ('publication.revision', 1023),
                     ('publication.record.boot_id', BOOT),
                     ('publication.record.boot_id', uid(6)),
                     ('publication.record.policy.service.pids_max', 48)]:
        changed = deepcopy(current)
        target = changed
        *parts, field = key.split('.')
        for part in parts:
            target = target[part]
        target[field] = val
        try:
            resource_launch.successor(original, changed, uid(5))
        except ValueError:
            c.reject('resource-successor', value=original, next=changed, boot=uid(5))
        else:
            raise AssertionError('legacy accepted changed successor')
    print('PASS cross-boot lineage and mismatched policy, epoch and runtime identity')
    print('PASS comparisons', c.matches, 'rejections', c.denials)


if __name__ == '__main__':
    with subprocess.Popen([str(Path(sys.argv[1]).resolve(strict=True))],
                          env={'PATH': '/nonexistent'}, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as process:
        contracts(Compare(process))
        process.stdin.close()
        assert process.wait(timeout=2) == 0
