"""Cross-check retained web, command and assistant records using the prior Python cases."""
import json
from pathlib import Path
import runpy
import sys

ROOT = Path.cwd()/'docs/evidence'
previous = runpy.run_path(str(ROOT/'serve-python-compact-wire-20261220/cases.py'))


def cases(tag):
    for row, content, status, headers in previous['cases'](tag):
        name = row['key'].split('/')[1]
        if not (name.startswith(('review-', 'input-', 'web-', 'native-')) or name == 'original'):
            continue
        assert status == 200 and headers == previous['JSON']
        yield dict(row, raw=content.decode('utf-8'))


if __name__ == '__main__':
    print(json.dumps(list(cases(sys.argv[1]))))
