"""Protected native entry shared by manual launch and optional host adapters."""
from contextlib import ExitStack
import ctypes
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from tools.serve_recovery import deployment, host_artifact as artifact, host_install as host
from tools.serve_recovery import ledger, lifecycle, outer_manager, outer_store
from tools.serve_recovery import resource_launch, service
from tools.serve_host import native


def no_new_privileges():
    libc = ctypes.CDLL(None, use_errno=True)
    ledger.require(libc.prctl(38, 1, 0, 0, 0) == 0, 'host entry requires no_new_privs')


def check(directory, *, pin_only=False):
    value = host.public(directory)
    ledger.require(os.getresuid() == (value['runtime_uid'],)*3 and
        os.getresgid() == (value['runtime_gid'],)*3, 'host runtime identity differs')
    artifact.verify(directory, value['artifact'])
    state = Path(value['state']); chosen = value['artifact']
    with deployment.claim(state, shared=True):
        # A pre-dispatch pin only restricts the later full admission. Do
        # not replace the original package verifier or mask its diagnostics.
        desc = value
        if not pin_only:
            desc = outer_manager.selected(state, chosen['package'], chosen['manifest_sha256'])
            ledger.require(desc['service_id'] == value['service_id'], 'host service identity differs')
            outer_manager.ready(state, desc)
        policy = lifecycle.read_family(state, desc, outer_store.Store)
    result = dict(checked=not pin_only, service_id=value['service_id'], runtime_uid=os.geteuid(),
                  manifest_sha256=chosen['manifest_sha256'], outer_enabled=policy['enabled'],
                  outer_revision=policy['revision'])
    if pin_only: result['policy_only'] = True
    return result


def probe(directory, checked):
    """Read-only intent plus an actual entry lock; never a business health claim."""
    value = host.public(directory); state = Path(value['state'])
    result = dict(checked, resume_needed=False, entry_owned=False, model_actions=False)
    if value['phase'] != 'ready' or not value['enabled']:
        return dict(result, reason='host_disabled')
    if not checked['outer_enabled']: return dict(result, reason='outer_disabled')
    with deployment.claim(state, shared=True), ExitStack() as locks:
        chosen = value['artifact']
        desc = lifecycle.selected_state(state, chosen['package'], chosen['manifest_sha256'])
        try:
            locks.enter_context(deployment.claim(state, name='outer-runtime.lock'))
        except BlockingIOError:
            return dict(result, entry_owned=True, reason='entry_already_owned')
        # A busy policy writer cannot prove that another entry owns the tree.
        policy = lifecycle.read_family(state, desc, outer_store.Store)
        result.update(outer_enabled=policy['enabled'], outer_revision=policy['revision'])
        if not policy['enabled']: return dict(result, reason='outer_disabled')
        if policy['revision'] != checked['outer_revision']:
            return dict(result, reason='outer_changed')
        core = native.read_ledger(dict(state=str(state), descriptor=desc))
        # A pending old tree still needs original-domain reconciliation,
        # even when STOPPED or protected; resume cannot activate its model.
        if policy['pending'] is not None:
            return dict(result, resume_needed=True, reason='original_tree_reconciliation')
        ledger.require(not core['active'], 'unbound core roles require explicit reconciliation')
        if core['desired'] != 'RUNNING': return dict(result, reason='operator_stopped')
        if core['quarantined'] or policy['protected']:
            return dict(result, reason='protected')
        return dict(result, resume_needed=True, reason='entry_absent')


def no_action(reason, *, rejected=False):
    print(json.dumps(dict(status='NO_ACTION', reason=reason, model_actions=False)))
    return 1 if rejected else 0


def stale_entry(operation, current):
    # A periodic ensure may harmlessly do nothing. A manual caller must know
    # that its requested start or entry did not take place.
    return no_action('host_changed' if current['enabled'] else 'host_disabled',
                     rejected=operation != 'ensure')


def privileged(directory, operation, *, daemon=False, systemd_trigger=False):
    ledger.require(os.geteuid() == 0, 'host entry requires explicit root invocation')
    automatic = operation == 'ensure'
    activate = operation == 'start'
    cancellation_uncertain = False
    dispatched = os.environ.pop(host.ENTRY_SELECTION, None)
    dispatched_policy = os.environ.pop(host.ENTRY_OUTER_REVISION, None)
    with host.exclusive(directory) as directory:
        value = host.load(directory)
        if (operation != 'stop' and dispatched is not None and
                dispatched != host.entry_selection(value)):
            return stale_entry(operation, value)
        ledger.require(value['phase'] in ('ready', 'revoking') and
            (operation in ('stop', 'ensure') or value['phase'] == 'ready' and value['enabled']),
            'host entry is disabled or not ready')
        root = artifact.verify(directory, value['artifact'])
        ledger.require(root == ROOT, 'privileged entry must execute the installed protected source')
        ledger.require(host.public(directory) == value, 'host private/public authority differs')
        if operation == 'stop' and value['enabled']:
            # Even an already STOPPED ledger may have a start in flight. Retire
            # the old selection before asking the ordinary runtime to stop.
            try:
                host.commit(directory, dict(value, revision=value['revision'] + 1))
            except (OSError, ValueError):
                # Still stop an existing service. Do not claim that an older
                # pending start was cancelled if publication failed.
                cancellation_uncertain = True
        if operation != 'stop':
            from tools.serve_recovery import host_handoff
            reason = host_handoff.admission(directory, value)
            if reason is not None and operation == 'ensure':
                return no_action(reason)
            ledger.require(reason is None, reason or 'host handoff admission denied')
        if systemd_trigger:
            from tools.serve_recovery import host_systemd
            ledger.require(operation == 'ensure', 'systemd trigger only permits native ensure')
            trigger = host_systemd.load(directory, value)
            if trigger['phase'] != 'registered' or not trigger['enabled']:
                return no_action('trigger_disabled')
        if operation != 'stop':
            if value['phase'] != 'ready' or not value['enabled']:
                return no_action('host_disabled')
            # Direct invocations have no dispatcher. Pin their original policy
            # before bootstrap and the permanent privilege drop as well.
            if automatic:
                checked = host.check_runtime(directory, value, probe=True)
                revision = str(checked['outer_revision'])
                if dispatched_policy is not None and dispatched_policy != revision:
                    return no_action('outer_changed' if checked['outer_enabled'] else 'outer_disabled')
                if not checked['resume_needed'] and not checked['entry_owned']:
                    print(json.dumps(dict(checked, status='NO_ACTION'), sort_keys=True)); return 0
            elif dispatched is not None and dispatched_policy is not None:
                # This cannot grant entry. The dropped runtime must match it
                # against the live policy before forking or opening a writer.
                ledger.require(dispatched_policy.isascii() and dispatched_policy.isdecimal() and
                               len(dispatched_policy) <= 20, 'invalid dispatched policy revision')
                revision = dispatched_policy
            else:
                revision = str(host.check_runtime(directory, value, pin_only=True)['outer_revision'])
            host.check_resource(value, renew=True)
    # Bootstrap owns no service tree, and no host admin lock crosses exec/fork.
    # Existing healthy roots can regain an issuer without acquiring their lock.
    from tools.serve_recovery import cold_client, cold_host
    cold = cold_host.ensure(directory) if operation != 'stop' else dict(selected=False)
    if operation == 'ensure' and not checked['resume_needed']:
        print(json.dumps(dict(checked, status='NO_ACTION', cold_issuer=cold), sort_keys=True)); return 0
    with host.exclusive(directory) as directory:
        current = host.load(directory)
        ledger.require(all(current[n] == value[n] for n in
            ('installation_id', 'service_id', 'runtime_uid', 'runtime_gid', 'state', 'artifact', 'resource')),
            'host entry selection changed during issuer setup')
        if operation != 'stop':
            from tools.serve_recovery import host_handoff
            ledger.require(host.public(directory) == current, 'host private/public authority differs')
            # An invocation admitted before disable/re-enable cannot consume the new
            # grant. Keep the admission lock through resource entry.
            if current['revision'] != value['revision']:
                return stale_entry(operation, current)
            ledger.require(current['phase'] == 'ready' and current['enabled'],
                           'host entry was disabled during issuer setup')
            host_handoff.require_admission(directory, current)
            if systemd_trigger:
                latest = host_systemd.load(directory, current)
                if latest != trigger:
                    return no_action('trigger_changed' if latest['enabled'] else 'trigger_disabled')
            ledger.require(cold_host.selected(current) == cold['selected'],
                           'host device selection changed during issuer setup')
        if operation == 'ensure':
            # The host lock was released for issuer setup. Operator intent and
            # runtime ownership can change without editing the host record.
            refreshed = host.check_runtime(directory, current, probe=True)
            if not refreshed['resume_needed']:
                print(json.dumps(dict(refreshed, status='NO_ACTION', cold_issuer=cold),
                                 sort_keys=True))
                return 0
            if refreshed['outer_revision'] != checked['outer_revision']:
                return no_action('outer_changed')
            operation = 'enter'; daemon = True
        if operation == 'start': operation = 'enter'
        command = [value['artifact']['python']['path'], '-I', '-B',
            str(root/'tools/serve_recovery/host_entry.py'),
            '--runtime-stop' if operation == 'stop' else '--runtime', '--directory', str(directory)]
        if daemon: command.append('--daemon')
        if activate: command.append('--activate')
        if operation == 'enter':
            command.extend(['--selection', host.entry_selection(current),
                            '--outer-revision', revision])
            if automatic: command.append('--automatic')
            if systemd_trigger:
                command.extend(['--trigger-revision', str(trigger['revision'])])
            host.check_resource(current, renew=True)
            env = host.entry_environment(current)
            os.environ.clear(); os.environ.update(env)
            if cold['selected']: os.environ[cold_client.ENVIRONMENT] = str(directory)
            resource_launch.enter(value['resource']['directory'], command)
        else:
            # Explicit stop needs no resource admission and works while the
            # host entry is disabled/revoking. Core stop owns its normal locks.
            if cancellation_uncertain: command.append('--cancellation-uncertain')
            no_new_privileges(); os.setgroups([])
            os.setresgid(value['runtime_gid'], value['runtime_gid'], value['runtime_gid'])
            os.setresuid(value['runtime_uid'], value['runtime_uid'], value['runtime_uid'])
            os.execve(command[0], command, host.environment())


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_mutually_exclusive_group(required=True)
    for name in ('check', 'probe', 'enter', 'start', 'ensure', 'stop', 'runtime', 'runtime-stop'):
        operations.add_argument('--'+name, action='store_true')
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--daemon', action='store_true')
    parser.add_argument('--activate', action='store_true')
    parser.add_argument('--selection')
    parser.add_argument('--outer-revision', type=int)
    parser.add_argument('--automatic', action='store_true')
    parser.add_argument('--trigger-revision', type=int)
    parser.add_argument('--cancellation-uncertain', action='store_true')
    parser.add_argument('--systemd-trigger', action='store_true')
    args = parser.parse_args(argv)
    ledger.require(not args.activate or args.runtime, 'activation flag requires the checked runtime entry')
    automatic = args.automatic
    ledger.require(args.runtime == (args.selection is not None) and
        args.runtime == (args.outer_revision is not None) and
        (not args.runtime or args.outer_revision >= 0) and
        (not automatic or args.runtime and args.daemon and not args.activate) and
        (args.trigger_revision is None or automatic) and
        (not args.cancellation_uncertain or args.runtime_stop), 'invalid host runtime restriction')
    if args.enter or args.start or args.ensure or args.stop:
        return privileged(args.directory, 'stop' if args.stop else 'ensure' if args.ensure else
                          'start' if args.start else 'enter',
                          daemon=args.daemon, systemd_trigger=args.systemd_trigger)
    ledger.require(not args.systemd_trigger, 'systemd trigger requires privileged ensure')
    no_new_privileges()
    checked = check(args.directory, pin_only=args.check and os.environ.get(host.PIN_OUTER_ONLY) == '1')
    if args.check or args.probe:
        print(json.dumps(probe(args.directory, checked) if args.probe else checked, sort_keys=True)); return 0
    value = host.public(args.directory); chosen = value['artifact']; state = Path(value['state'])
    if args.runtime_stop:
        result = service.main(['stop', '--state', str(state)],
                              package=Path(chosen['package']), digest=chosen['manifest_sha256'])
        if args.cancellation_uncertain:
            print('Pending host start cancellation unconfirmed', file=sys.stderr)
            return 1
        return result
    admission = dict(directory=str(args.directory), selection=args.selection, activate=args.activate,
        outer_revision=args.outer_revision,
        trigger_revision=args.trigger_revision)
    if args.selection != host.entry_selection(value) or not value['enabled']:
        return stale_entry('ensure' if automatic else 'enter', value)
    if not checked['outer_enabled'] or admission['outer_revision'] != checked['outer_revision']:
        return no_action('outer_changed' if checked['outer_enabled'] else 'outer_disabled',
                         rejected=not automatic)
    # Only explicit start activates; ordinary entry/ensure preserve STOPPED.
    if args.daemon:
        from tools.serve_recovery import outer_daemon
        result = outer_daemon.start(state, Path(chosen['package']), chosen['manifest_sha256'],
                                    activate=args.activate, timeout=30, admission=admission)
    else:
        from tools.serve_recovery import outer_runtime
        result = outer_runtime.run(state, Path(chosen['package']), chosen['manifest_sha256'],
                                   activate=args.activate, admission=admission)
    print(json.dumps(result, sort_keys=True))
    if result.get('status') == 'NO_ACTION': return int(not automatic)
    return 1 if args.daemon and result.get('startup_confirmed') is not True else 0


if __name__ == '__main__': raise SystemExit(main())
