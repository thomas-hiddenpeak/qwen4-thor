"""Exercise the CPU fixture's failure messages without changing the supervisor."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools.serve_service.test_service import Case, pkg, sup


def run(fault):
    test = Case('test_orphan_grammar_like_child_is_reaped')
    exists = Path.exists
    identify = sup.process_identity
    stop = sup.processes.stop_children
    save = pkg.save
    groups = set()
    children = set()
    supplied = None
    old_descendant = None

    def record(first, second, msg=None):
        nonlocal supplied
        if first != second:
            supplied = dict(msg, rc=first[0])
        return compare(first, second, msg)

    def status(pid):
        if pid != os.getpid():
            children.add(pid)
            if fault == 'identity' and len(children) == 2:
                raise ProcessLookupError('replacement identity unavailable')
        return identify(pid)

    def visible(path):
        # Inject a stale observation at the fixture only. Actual teardown
        # always uses the normal process-group implementation.
        if fault == 'visible' and path == old_descendant:
            return True
        return exists(path)

    def write(path, *args, **kwargs):
        if fault == 'stop' and path.name == 'stop.request.json':
            raise OSError('stop request write failed')
        return save(path, *args, **kwargs)

    def clean(managed, *args, **kwargs):
        nonlocal old_descendant
        groups.add(managed['backend'].pid)
        stop(managed, *args, **kwargs)
        if fault == 'visible' and len(groups) == 1:
            # The replacement may overwrite this file before its first observation.
            pid = int((test.root/'grandchild.pid').read_text())
            old_descendant = Path(f'/proc/{pid}')
        if fault == 'confirmation' and len(groups) == 2:
            raise RuntimeError('cleanup confirmation unavailable')

    compare = test.assertEqual
    with ExitStack() as stack:
        for obj, name, replacement in [(Path, 'exists', visible), (sup, 'process_identity', status),
                                       (pkg, 'save', write), (sup.processes, 'stop_children', clean),
                                       (test, 'assertEqual', record)]:
            stack.enter_context(patch.object(obj, name, replacement))
        result = test.run()

    assert len(groups) == 2 and not any(sup.processes.group_members(pid) for pid in groups)
    assert not result.errors and result.testsRun == 1 and not result.skipped
    if fault == 'none':
        assert result.wasSuccessful() and supplied is None
        return dict(outcome='pass', groups_drained=2)
    assert len(result.failures) == 1 and supplied is not None
    assert repr({k: v for k, v in supplied.items() if k != 'rc'}) in result.failures[0][1]
    return dict(outcome='assertion', groups_drained=2, details=supplied)


if __name__ == '__main__':
    rows = {case: run(case) for case in ('none', 'visible', 'identity', 'stop', 'confirmation')}
    print(json.dumps(rows, indent=2))
