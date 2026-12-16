"""Replay the actual page checker with the pinned protocol environment."""
from collections import Counter
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2])]
from turns import cuts, full, key, page
from tools.ci.selected_unit import schema_versions_match
from tools.examples.chat_client import restore_stored_messages
from tools.serve_chat_storage.python_client import _check_slice

assert schema_versions_match()
checks = {}
for desc in (False, True):
    for label, rows, start, stop, valid in cuts():
        options, payload = page(rows, start, stop, desc)
        name = options['order'] + '-' + label
        try:
            _check_slice(payload, key, options, len(rows))
        except ValueError:
            assert not valid, name
            checks[name] = 'ValueError'
        else:
            assert valid, name
            checks[name] = True
assert Counter(checks.values()) == {True: 24, 'ValueError': 40}


def checked_pages(rows, size):
    for start in range(0, len(rows), size):
        options, result = page(rows, start, min(start + size, len(rows)))
        options['limit'] = size
        requests.append(name)
        _check_slice(result, key, options, len(rows))
        yield result


requests, complete = [], {}
for label, rows, valid in full():
    for size in (1, 2, 6):
        name = label + '-' + str(size)
        try:
            result = restore_stored_messages(key, checked_pages(rows, size), expected_count=len(rows))
        except ValueError as exc:
            assert not valid, name
            complete[name] = type(exc).__name__
        else:
            assert valid and [i['role'] for i in result] == [i['role'] for i in rows]
            complete[name] = True
assert len(requests) == 102 and len(complete) == 57 and sum(v is True for v in complete.values()) == 15
print(json.dumps(dict(pages=checks, histories=complete, requests=requests), sort_keys=True, indent=2))
