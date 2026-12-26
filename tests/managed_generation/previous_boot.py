"""Synthetic historical state only. The current boot is always read by C++."""
import uuid

from tools.serve_recovery import access_store, ledger, outer_store, store
from tools.serve_recovery.test_outer_reconcile import cycle, read_core, read_outer, transact


def history(root, sid, digest, mode):
    now = store.stamp()
    stamp = now if mode == 'same' else ledger.Stamp(str(uuid.uuid4()), now.monotonic_ns)
    owner = dict(pid=123, start_ticks=456, boot_id=stamp.boot_id)
    binding = access_store.binding(root, sid)
    with store.Store(root, sid, clock=lambda: stamp) as writer:
        transact(writer, 'desired', state='RUNNING')
    ticket = str(uuid.uuid4())
    args = dict(core=read_core(root, sid), ticket=ticket,
                manifest_sha256='d' * 64 if mode == 'foreign' else digest,
                cleanup_verified=True, identity_valid=True,
                custody=dict(supervisor=owner, tree_scope=str(uuid.uuid4()),
                             instance_token=str(uuid.uuid4())))
    if mode == 'resource':
        from resource_contract import binding as sample
        args['resource'] = sample()
        public = args['resource']['publication']
        public['service_id'] = public['record']['service_id'] = sid
        public['record']['boot_id'] = stamp.boot_id
    outer_store.commit_once(binding, 'request', args, clock=lambda: stamp)
    assert read_outer(binding)['pending']['ticket'] == ticket
    if mode == 'idle':
        outer_store.commit_once(binding, 'retired', dict(ticket=ticket, verified=True),
                                clock=lambda: stamp)
        return
    if mode == 'current':
        stamp = now
    with store.Store(root, sid, clock=lambda: stamp) as writer:
        cycle(writer, dict(owner, boot_id=stamp.boot_id), leave=True)
        if mode == 'quarantine':
            transact(writer, 'fault', generation=1, fingerprint='f' * 64, unknown=False)
            transact(writer, 'quarantine', reason='device_failure')
            transact(writer, 'desired', state='STOPPED')
    if mode in ('partial', 'advance', 'replaced'):
        epoch = (ledger.Stamp(str(uuid.uuid4()), now.monotonic_ns)
                 if mode == 'advance' else now)
        outer_store.commit_once(binding, 'prepare_reboot',
                                dict(core=read_core(root, sid), ticket=ticket),
                                clock=lambda: epoch)
    if mode in ('partial', 'advance', 'replaced', 'uncertain'):
        with store.Store(root, sid) as writer:
            if mode != 'uncertain':
                transact(writer, 'retired', role='model',
                         ticket=writer.state['active']['model']['ticket'], verified=True)
            if mode == 'replaced':
                # A previously authorized gateway acquired a new owner after
                # the checkpoint. No part of that checkpoint may now retire.
                transact(writer, 'spawned', role='gateway',
                         ticket=writer.state['active']['gateway']['ticket'],
                         owner=dict(owner, boot_id=now.boot_id))
            else:
                transact(writer, 'desired', state='STOPPED')
