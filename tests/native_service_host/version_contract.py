"""Differential version policy and durable replay. Synthetic CPU state only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_recovery import access_store, ledger, version_store
from tools.serve_recovery import version_policy as policy
from tools.serve_recovery.test_version_policy import PolicyTests

if not __debug__:
    raise SystemExit("Assertions required")


def tests(process, directory):
    case = PolicyTests()
    case.setUp()
    matches = denials = 0

    def compare(expected, **args):
        nonlocal matches, denials
        process.stdin.write(ledger.canonical(args) + b'\n')
        process.stdin.flush()
        actual = json.loads(process.stdout.readline())
        if expected is None:
            assert 'error' in actual, args
            denials += 1
        else:
            assert actual == expected, (args, actual)
            matches += 1

    def check(value, op, result, args, revision=None):
        req = dict(operation=op, args=args, id=case.request,
                   expected_revision=value['revision'] if revision is None else revision)
        compare(result, op='version', value=value, request=req, boot=case.boot)

    def observe(event, proof):
        try:
            expected = policy.observe(case.state, event, proof, case.request)
        except ValueError:
            expected = None
        check(case.state, 'observe', expected, dict(event=event, proof=proof))

    for role, generation in case.proof['generations'].items():
        for sig in (0, 4, 6, 9, 11, 15):
            observe(dict(case.event, role=role, generation=generation, signal=sig), case.proof)
    for kind in ('NVML_UNAVAILABLE', 'LOG_UNAVAILABLE', 'METRICS_UNAVAILABLE',
                 'DEVICE_FAILURE', 'RESOURCE_EXHAUSTED', 'STATE_UNAVAILABLE',
                 'UNKNOWN_MODEL_EXIT', 'EXECUTION_DEADLINE', 'execution_contract_failure'):
        observe(dict(case.event, kind=kind, signal=0), case.proof)
    for guard in policy.GUARDS:
        observe(case.event, dict(case.proof, **{guard: False}))
    for change in (dict(desired='STOPPED'), dict(termination_requested=True),
                   dict(boot_id=str(uuid.uuid4())), dict(payload_sha256='f'*64)):
        observe(case.event, dict(case.proof, **change))
    observe(dict(case.event, generation=4), case.proof)
    pending = case.pending()
    facts = case.fallback_proof()
    finish = dict(proof=facts, binding_sha256='d'*64)
    done = policy.finish(pending, facts, 'd'*64)
    check(pending, 'finish', done, finish)
    check(pending, 'finish', None, finish, 0)
    check(pending, 'finish', None, dict(finish, binding_sha256='b'*64))
    check(done, 'finish', None, finish)
    check(case.state, 'finish', None, finish)
    for key, n in case.proof['generations'].items():
        old = dict(facts, generations=dict(facts['generations'], **{key: n}))
        check(pending, 'finish', None, dict(finish, proof=old))
    event = dict(case.event, generation=6, payload_sha256='c'*64)
    terminal = policy.observe(done, event, facts, case.request)
    for current in (pending, done, terminal):
        result = None if current == terminal else policy.observe(current, event, facts, case.request)
        check(current, 'observe', result, dict(event=event, proof=facts))
    for state in (case.state, pending, done, terminal):
        resumed = policy.resume(state, case.boot)
        check(state, 'resume', resumed, dict(boot_id=case.boot))
        prep = dict(payload=policy.launch_payload(state), root_manifest_sha256='0'*64,
                    cleanup_complete=True, roles_retired=True, lease_continuous=True)
        check(state, 'prepare', None if state == terminal else resumed, prep)
        for field in ('cleanup_complete', 'roles_retired', 'lease_continuous'):
            check(state, 'prepare', None, dict(prep, **{field: False}))
        check(state, 'prepare', None, dict(prep, payload='other'))
    # Restore the exact pre-rename window for each operation. Compare the
    # whole receipt envelope, including the predecessor hash and retained IDs.
    path = directory/'fixture'
    path.mkdir(mode=0o700)
    service = str(uuid.uuid4())
    binding = access_store.binding(path, service)
    access_store.bootstrap_bound(binding, case.state, version_store.Store)
    current = path/'version-selection/policy.json'
    staged = current.with_suffix('.pending')
    for outcome in [pending, done, terminal]:
        before = current.read_bytes()
        with version_store.open_bound(binding) as writer:
            writer.transact(case.request if outcome == pending else str(uuid.uuid4()),
                            outcome['revision']-1, outcome)
        after = current.read_bytes()
        current.rename(staged)
        current.write_bytes(before)
        staged.write_bytes(after[:61])
        compare(None, op='version-replay', service=service)
        assert current.read_bytes() == before
        staged.write_bytes(after)
        for _ in range(2):
            compare(outcome, op='version-replay', service=service)
            assert current.read_bytes() == after and not staged.exists()
    return dict(matches=matches, rejections=denials, interrupted=3)


if __name__ == '__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as work:
        with subprocess.Popen([Path(sys.argv[1]).resolve()], cwd=work, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as process:
            result = tests(process, Path(work))
            process.stdin.close()
            assert process.wait(timeout=3) == 0
    print('PASS versions', json.dumps(result))
