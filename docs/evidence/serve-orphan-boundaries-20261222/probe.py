"""Exercise bounded startup, stop, cleanup and identity failures on CPU groups."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools.serve_service.test_service import Case, pkg, sup


def run(phase):
    test = Case('test_orphan_grammar_like_child_is_reaped')
    compare = test.assertEqual
    save = pkg.save
    identify = sup.process_identity
    stop = sup.processes.stop_children
    members = sup.processes.group_members
    leaders, marks, drained = [], [], []
    assertion = None
    delayed = False
    first_orphan = None
    scan = 0
    start = time.monotonic()

    def mark(event):
        marks.append([event, round(1000 * (time.monotonic() - start), 3)])

    def hold(at):
        nonlocal delayed
        if phase == at and not delayed:
            delayed = True
            mark('hold')
            time.sleep(.75 if at == 'cleanup' else .13)
            mark('resume')

    def receipt(path, *args, **kwargs):
        value = save(path, *args, **kwargs)
        if path.name == 'attempt-2.json':
            mark('registered')
            hold('registration')
        if path.name == 'stop.request.json':
            mark('stop-written')
            hold('stop')
        return value

    def identity(pid):
        if pid == os.getpid() or pid in leaders:
            return identify(pid)
        # Popen already returned. Remember the group even when identity
        # lookup fails, so the probe can check its actual teardown.
        leaders.append(pid)
        label = 'identity-' + str(len(leaders))
        if len(leaders) == 2:
            assert first_orphan and not Path('/proc', str(first_orphan)).exists()
        if phase == label:
            mark(label + '-unavailable')
            raise ProcessLookupError(label + ' unavailable')
        info = identify(pid)
        mark(label)
        return info

    def observe_group(pid):
        nonlocal scan
        # Stop_children scans before and after signalling. Preserve the
        # actual snapshot of this fixture, even if it ages before use.
        group = members(pid)
        if len(leaders) == 2 and pid == leaders[1]:
            scan += 1
            if scan == 2 and group:
                mark('second-scan')
                hold('cleanup')
        return group

    def clean(children, *args, **kwargs):
        nonlocal first_orphan
        pid = children['backend'].pid
        if pid not in leaders:
            # Never make cleanup depend on the diagnostic bookkeeping.
            return stop(children, *args, **kwargs)
        ordinal = str(leaders.index(pid) + 1)
        mark('begin-clean-' + ordinal)
        try:
            stop(children, *args, **kwargs)
        except RuntimeError:
            mark('failed-clean-' + ordinal)
            raise
        mark('end-clean-' + ordinal)
        if pid == leaders[0]:
            # Early failures may precede the fork or PID write. Never
            # replace the original exception with a diagnostic read error.
            try:
                first_orphan = int((test.root/'grandchild.pid').read_text())
            except (OSError, ValueError):
                first_orphan = None
        drained.append(pid)

    def record(actual, expected, msg=None):
        nonlocal assertion
        if actual != expected:
            assertion = dict(msg, rc=actual[0])
        return compare(actual, expected, msg)

    with ExitStack() as stack:
        for obj, name, replacement in [(pkg, 'save', receipt), (sup, 'process_identity', identity),
                                       (sup.processes, 'group_members', observe_group),
                                       (sup.processes, 'stop_children', clean), (test, 'assertEqual', record)]:
            stack.enter_context(patch.object(obj, name, replacement))
        result = test.run()
    mark('finished')
    assert not result.errors and not result.skipped and result.testsRun == 1, result.errors
    assert len(leaders) == (1 if phase == 'identity-1' else 2)
    assert leaders == drained and not any(members(pid) for pid in leaders)
    assert delayed == (phase in ('registration', 'stop', 'cleanup'))
    if phase in ('control', 'stop'):
        assert result.wasSuccessful() and assertion is None, result.failures
    else:
        assert len(result.failures) == 1 and assertion, result.failures
        assert repr({k: v for k, v in assertion.items() if k != 'rc'}) in result.failures[0][1]
    return dict(events=marks, assertion=assertion, groups_drained=len(drained),
                old_descendant_absent_at_second_identity=True if len(leaders) == 2 else None)


if __name__ == '__main__':
    for phase in ('control', 'registration', 'stop', 'cleanup', 'identity-1', 'identity-2'):
        print(json.dumps(dict(phase=phase, **run(phase))), flush=True)
