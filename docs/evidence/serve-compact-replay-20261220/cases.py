"""Append public controls to the archived custom tool history probes."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
prior = runpy.run_path(str(HERE.parent/'serve-node-compact-tools-20261220/cases.py'))['cases']
legacy = {'custom-file', 'custom-image', 'interleaved'}


def cases(tag):
    for row in prior(tag):
        if row['key'].split('/')[1] not in legacy:
            yield row
            continue
        assert row['valid'] and 'resume' not in row
        yield dict(row, valid=False, archive=True)
        # Build an independent control, never repair an actual reply for replay.
        public = deepcopy(row)
        custom = [i for i in public['window']['output'] if i['type'].startswith('custom_tool_call')]
        assert len(custom) == 2
        for item in custom:
            assert item.pop('status') == 'completed'
        yield dict(public, key=row['key']+'-public')


if __name__ == '__main__':
    print(json.dumps(list(cases(sys.argv[1]))))
