"""Only replay the original program requests and responses in this extra cohort."""
from pathlib import Path
import json
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'serve-response-program-binding-20261214'))
import programs


def originals():
    rows = programs.originals()
    assert len(rows) == 9
    for row in rows.values():
        # The selected runner already covers suffix and interrupted replay.
        row.pop('wire', None)
    return rows


def check(directory):
    with patch.object(programs.replay, 'matrix', originals):
        return programs.replay.read(directory, 'after')


if __name__ == '__main__':
    if sys.argv[1] == 'sdk':
        with patch.object(programs.replay, 'matrix', originals):
            result = programs.replay.sdk.run(json.loads(Path(sys.argv[2]).read_bytes()),
                                             programs.replay.transport())
    else:
        result = check(Path(sys.argv[1]))
    print(json.dumps(result, indent=2))
