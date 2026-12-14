"""Cross-check both generations of the program and context contracts."""
from copy import deepcopy
from pathlib import Path
import json
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
CONTEXT = HERE.parent / 'serve-response-context-20261214'
PROGRAM = HERE.parent / 'serve-response-program-binding-20261214'
sys.path[:0] = [str(CONTEXT), str(PROGRAM)]
import context
import programs


def programs_today():
    rows = programs.matrix()
    for kind, key in (('function', 'previous_response_id'), ('custom', 'conversation')):
        name = 'resume-' + kind
        row = rows[name]
        assert key not in row['request'] and row['resource'][key]
        # The old fixture removed the request reference but kept it in
        # the terminal. Keep the exact mismatch, then add a consistent pair.
        rows['inline-' + kind] = deepcopy(row)
        rows['inline-' + kind]['resource'][key] = None
        row['valid'] = False
    return rows


def run(directory):
    expected = json.loads((CONTEXT / 'after.json').read_bytes())
    assert context.run(directory, 'after') == expected
    historical = json.loads((PROGRAM / 'after.json').read_bytes())
    actual = programs.read(directory, 'before')
    assert [k for k in actual if actual[k] != historical[k]] == ['resume-function', 'resume-custom']
    with patch.object(programs.replay, 'matrix', programs_today):
        current = programs.replay.read(directory, 'after')
    assert current == dict(actual, **{'inline-function': True, 'inline-custom': True})
    return dict(context_cases=len(expected), original_program_cases=len(historical),
                retained_mismatches=[k for k in actual if actual[k] != historical[k]],
                self_contained={k: v for k, v in current.items() if k.startswith('inline-')},
                original_recordings=sum('wire' in row for row in programs_today().values()),
                program_cases=len(current), accepted=sum(current.values()))


if __name__ == '__main__':
    print(json.dumps(run(Path(sys.argv[1])), indent=2))
