"""Synthetic historical state only. The current boot is always read by C++."""
from copy import deepcopy
import os
import uuid

from tools.serve_recovery import access_store, journal, ledger, outer_store, store
from tools.serve_recovery.test_outer_reconcile import cycle, read_core, read_outer, transact


def history(root, sid, digest, mode, *, domain=None):
    now = store.stamp()
    same = mode.startswith('live-') or mode in ('same', 'same-empty', 'same-stop', 'live', 'mismatch')
    stamp = now if same else ledger.Stamp(str(uuid.uuid4()), now.monotonic_ns)
    owner = dict(pid=123, start_ticks=456, boot_id=stamp.boot_id)
    if mode == 'live':
        owner.update(pid=os.getpid(), start_ticks=journal.process_start(os.getpid()))
    binding = access_store.binding(root, sid)
    with store.Store(root, sid, clock=lambda: stamp) as writer:
        transact(writer, 'desired', state='RUNNING')
    ticket = str(uuid.uuid4())
    args = dict(core=read_core(root, sid), ticket=ticket,
                manifest_sha256='d' * 64 if mode == 'foreign' else digest,
                cleanup_verified=True, identity_valid=True,
                custody=dict(supervisor=owner, tree_scope=str(uuid.uuid4()),
                             instance_token=str(uuid.uuid4())))
    if domain:
        prior = deepcopy(domain)
        public = prior['publication']
        if not same:
            public['record']['boot_id'] = stamp.boot_id
            if mode != 'stale':
                public['revision'] -= 1
        if mode == 'mismatch':
            prior['directory'] += '-other'
        args['resource'] = prior
    elif mode == 'resource':
        from resource_contract import binding as sample
        args['resource'] = sample()
        public = args['resource']['publication']
        public['service_id'] = public['record']['service_id'] = sid
        public['record']['boot_id'] = stamp.boot_id
    outer_store.commit_once(binding, 'request', args, clock=lambda: stamp)
    assert read_outer(binding)['pending']['ticket'] == ticket
    if mode == 'live-guardian':
        guardian = dict(owner, pid=os.getpid(), start_ticks=journal.process_start(os.getpid()))
        outer_store.commit_once(binding, 'spawned', dict(ticket=ticket, owner=guardian),
                                clock=lambda: stamp)
    if mode == 'same-empty':
        return
    if mode == 'idle':
        outer_store.commit_once(binding, 'retired', dict(ticket=ticket, verified=True),
                                clock=lambda: stamp)
        return
    if mode == 'current':
        stamp = now
    with store.Store(root, sid, clock=lambda: stamp) as writer:
        if mode in ('live-model', 'live-controller', 'live-gateway'):
            for role in ledger.ROLES:
                result = transact(writer, 'authorize', role=role,
                                  proof={k: True for k in ledger.PROOFS})
                assert result['allowed']
                identity = dict(owner)
                if mode == 'live-' + role:
                    identity.update(pid=os.getpid(), start_ticks=journal.process_start(os.getpid()))
                transact(writer, 'spawned', role=role, ticket=result['grant']['ticket'],
                         owner=identity)
        else:
            cycle(writer, dict(owner, boot_id=stamp.boot_id), leave=True)
        if mode == 'same-stop':
            transact(writer, 'desired', state='STOPPED')
        if mode == 'quarantine':
            transact(writer, 'fault', generation=1, fingerprint='f' * 64, unknown=False)
            transact(writer, 'quarantine', reason='device_failure')
            transact(writer, 'desired', state='STOPPED')
    if mode in ('partial', 'advance', 'replaced'):
        epoch = (ledger.Stamp(str(uuid.uuid4()), now.monotonic_ns)
                 if mode == 'advance' else now)
        checkpoint = dict(core=read_core(root, sid), ticket=ticket)
        if domain:
            checkpoint['resource'] = domain
        outer_store.commit_once(binding, 'prepare_reboot', checkpoint,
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
