"""Prepare or explicitly execute a private v29 validation plan on Thor."""
import argparse
import json
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'tools/evalscope')]
from tools.release.release import child_subreaper
from tools.serve_recovery import journal
from tools.serve_soak import evidence, managed_actor, managed_guard
from tools.serve_soak import managed_plan as binding
from tools.serve_soak import native_report, native_stage
from tools.serve_soak.native_contract import require

SCRIPT = Path(__file__).resolve()


def prepare(out, profile):
    out = out.absolute()
    require(out.parent.resolve(strict=True) == out.parent and
            out.is_relative_to(ROOT/'.q4t-work'), 'use a new private work directory')
    out.mkdir(mode=0o700)
    plan = binding.make(out, profile, str(uuid.uuid4()), binding.git('rev-parse', 'HEAD'))
    path = out/'plan.json'
    native_stage.save(path, plan)
    digest = binding.sha(path)
    args = ['/usr/bin/python3', '-IB', str(SCRIPT), '--plan', str(path), '--sha256', digest]
    entry = out/'operator'
    entry.write_text('#!/bin/sh\nset -eu\nexec '+shlex.join(args)+' "$@"\n')
    entry.chmod(0o700)
    native_stage.save(out/'handoff.json', dict(plan=str(path), plan_sha256=digest,
        automatically_started=False, user_runs_day=True, installed_service_started=False,
        commands={k: [str(entry), k] for k in (
            'check', 'run-'+profile, 'status', 'stop', 'verify')}))
    print(json.dumps(dict(plan=str(path), sha256=digest, model_actions=0)))


def control(path, digest, action):
    # Stop remains available even if a preflight condition, such as disk
    # space, the checkout, or the installed registration, has since changed.
    require(binding.sha(path) == digest, 'operator plan changed')
    plan = binding.read(path)
    out = path.parent
    require(path == path.resolve(strict=True) and str(out) == plan['output']
            and out.is_relative_to(ROOT/'.q4t-work') and (out/'state').resolve() == out/'state',
            'private state path changed')
    package = Path(plan['package']['package'])
    require(binding.sha(package/'manifest.json') == plan['package']['manifest_sha256']
            and binding.sha(package/'bin/q4t') == binding.read(package/'manifest.json')['files']['bin/q4t']
            and binding.read(out/'state/service.json')['service_id'] == plan['service_id'],
            'private dispatcher or identity changed')
    cmd = [str(package/'bin/q4t'), 'service', 'managed-'+action, *managed_actor.arguments(plan)]
    owner = binding.read(out/'execution/owner.json')
    require(owner['service_id'] == plan['service_id'], 'operator addresses a different service')
    proc = Path('/proc')/str(owner['pid'])
    if proc.exists() and journal.process_start(owner['pid']) == owner['ticks']:
        ns = proc/'ns/net'
        require(ns.stat().st_ino == owner['net'] != os.stat('/proc/self/ns/net').st_ino
                and proc.stat().st_uid == os.getuid() and os.getuid() != 0,
                'cannot identify private network namespace')
        cmd = ['sudo', '-n', '/usr/bin/nsenter', '--net='+str(ns), '--',
               '/usr/bin/setpriv', '--reuid', str(os.getuid()), '--regid', str(os.getgid()),
               '--init-groups', '--reset-env', '/usr/bin/env', 'PATH=/nonexistent', *cmd]
    else:
        require(action == 'status', 'no live owner for this validation')
    return subprocess.call(cmd, timeout=65)


def require_isolated(plan):
    require(os.geteuid() != 0 and [name for _, name in socket.if_nameindex()] == ['lo']
            and all(os.stat('/proc/self/ns/'+n).st_ino != int(os.environ['Q4T_SOAK_HOST_'+n.upper()])
                    for n in ('mnt', 'net')), 'private mount and network namespaces required')
    mounts = {s.split()[4] for s in Path('/proc/self/mountinfo').read_text().splitlines()}
    require(all(str(p) in mounts for p in managed_guard.images(plan['package']['package'])),
            'execution budget mounts missing')


def unused(out):
    require(all(not os.path.lexists(out/name) for name in (
        'execution', 'state', 'private-default', 'lease', 'guard.log', 'run.json',
        'capture', 'seal.json', 'verified.json')), 'preserve previous attempt')
    evidence.require_disk_reserve(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'check', 'run-short', 'run-day',
                         'status', 'stop', 'verify', 'guard', 'actor'))
    parser.add_argument('--profile', choices=('short', 'day'))
    parser.add_argument('--output', type=Path)
    parser.add_argument('--plan', type=Path)
    parser.add_argument('--sha256')
    args = parser.parse_args()
    if args.action == 'prepare':
        require(args.output and args.profile and not args.plan and not args.sha256,
                'prepare requires output and profile only')
        return prepare(args.output, args.profile)
    require(args.plan and args.sha256 and not args.output and not args.profile,
            'use the handoff with an independently pinned plan')
    path, digest = args.plan.absolute(), args.sha256
    if args.action in ('status', 'stop'):
        return control(path, digest, args.action)
    plan = binding.check(path, digest)
    out = path.parent
    if args.action == 'verify':
        verified = native_report.check(out)
        require(verified == binding.read(out/'verified.json'), 'original report changed')
        print(json.dumps(verified))
        return 0
    if args.action == 'actor':
        require_isolated(plan)
        evidence.require_disk_reserve(out)
        with child_subreaper():
            return managed_actor.ManagedStage(plan, path, digest).run()
    unused(out)
    if args.action == 'check':
        print(json.dumps(dict(source_verified=True, profile=plan['profile'], model_actions=0,
                              package=plan['package'], checks_only=True)))
        return 0
    def invocation(action):
        return [str(SCRIPT), action, '--plan', str(path), '--sha256', digest]
    package = plan['package']['package']
    if args.action == 'guard':
        require_isolated(plan)
        gate = managed_guard.ExecutionGate(package, out)
        with child_subreaper():
            return native_stage.guarded_run(plan, path, actor=invocation('actor'), gate=gate)
    require(args.action == 'run-'+plan['profile'], 'explicit profile selection required')
    return managed_guard.enter(package, ROOT, invocation('guard'))


if __name__ == '__main__':
    os.umask(0o077)
    raise SystemExit(main())
