"""Compare the original release lookup to the new reader using the retained rev792 fixture."""
from contextlib import redirect_stdout
import importlib.util
import io
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
from tools.examples import test_response_project_receipt as test


def observe(module, turn, problem):
    case = test.ResponsesRecoveryTests()
    case.setUp()
    try:
        api = case.api
        if turn == 'call':
            api.pending = 'in_progress'
        else:
            api.cut = 2
        try:
            case.job().start(capabilities=case.caps)
        except (module.responses.ResponseStreamProtocolError, module.responses.ResponsePending):
            if turn == 'answer':
                api.pending = 'in_progress'
                with case.assertRaises(module.responses.ResponsePending):
                    case.resume()
        else:
            raise AssertionError('expected a pending call or cut answer')
        resource = getattr(api, turn)
        baseline = resource['created_at']
        if problem == 'timestamp':
            resource['created_at'] += 1
        api.pending = 'queued' if problem == 'regress' else None
        try:
            outcome = 'delivered rev' + str(case.resume()['publication_revision'])
        except (module.responses.ResponsePending, module.responses.ResponseStreamProtocolError) as error:
            outcome = type(error).__name__ + ' ' + str(error)
        print(turn, problem, baseline, outcome, 'reads', case.read.call_count,
              'requests', [r[0] for r in api.requests])
    finally:
        case.doCleanups()


if __name__ == '__main__':
    assert __debug__
    spec = importlib.util.spec_from_file_location('previous_lookup', sys.argv[1])
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    for module, name in [(old, 'probe.log'), (test.lookup, 'probe-fixed.log')]:
        report = io.StringIO()
        with patch.object(test, 'lookup', module), redirect_stdout(report):
            for turn in ('call', 'answer'):
                for variant in ('stable', 'timestamp', 'regress'):
                    observe(module, turn, variant)
        assert report.getvalue() == Path(__file__).with_name(name).read_text(), report.getvalue()
        print(name, 'matched')
