"""Build page cuts from two real records and controlled tool batches."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-stored-page-http-20261216'
fixtures = runpy.run_path(str(PRIOR / 'fixtures.py'))
records = list(fixtures['samples']())
key = records[0][1]
source = records[0][3]['data'] + records[1][3]['data']
user, _, _, assistant, tool, _ = source
call = assistant['tool_calls'][0]
assert call['id'] == tool['tool_call_id']
custom = dict(id='other', type='custom', custom=dict(name='note', input='查询'))
batch = dict(assistant, tool_calls=[call, custom])
other = dict(tool, tool_call_id='other')
legacy = dict(role='assistant', content=None, content_parts=None, tool_calls=[],
              function_call=dict(name='find', arguments='{}'))
function = dict(role='function', content=None, content_parts=None, name='find')
plain = dict(role='tool', content='answer', content_parts=None)
anonymous = dict(assistant, tool_calls=[dict(name='find', arguments='{}')])


def page(rows, start=0, stop=None, desc=False):
    stop = len(rows) if stop is None else stop
    data = [dict(deepcopy(rows[i]), id=source[i]['id']) for i in range(start, stop)]
    opts = dict(order='desc' if desc else 'asc', limit=len(data))
    if desc:
        data.reverse()
        if stop < len(rows):
            opts['after'] = source[stop]['id']
    elif start:
        opts['after'] = source[start - 1]['id']
    result = dict(object='list', data=data, first_id=data[0]['id'], last_id=data[-1]['id'],
                  has_more=start > 0 if desc else stop < len(rows))
    return opts, result


def full():
    yield 'native', source, True
    yield 'mixed', [user, batch, other, tool, user], True
    yield 'reuse', [assistant, tool, assistant, tool], True
    yield 'legacy-null', [user, legacy, function], True
    yield 'unlabelled', [user, anonymous, plain, plain], True
    yield 'swapped-id', [user, assistant, other, user], False
    yield 'duplicate-id', [user, dict(batch, tool_calls=[call, call]), tool, tool], False
    yield 'duplicate-result', [user, batch, tool, tool], False
    yield 'missing-result', [batch, tool], False
    yield 'tool-interrupted', [batch, tool, user, other], False
    yield 'orphan', [tool, user], False
    yield 'extra-result', [assistant, tool, plain], False
    yield 'caller-as-user', [dict(user, tool_calls=[call]), user], False
    yield 'out-of-role-key', [dict(user, tool_call_id='other')], False
    yield 'legacy-mismatch', [legacy, dict(function, name='other')], False
    yield 'legacy-missing', [user, legacy], False
    yield 'legacy-orphan', [function, user], False
    yield 'legacy-interrupted', [legacy, user, function], False
    yield 'missing-value', [assistant, dict(tool, content=None, content_parts=None)], False


def cuts():
    for name, rows, valid in full():
        yield name, rows, 0, len(rows), valid
    parallel = [user, batch, other, tool, user]
    for start, stop in [(1, 2), (0, 3), (2, 4), (3, 5)]:
        yield f'cut-{start}-{stop}', parallel, start, stop, True
    yield 'legacy-left', [user, legacy, function], 1, 2, True
    yield 'legacy-right', [user, legacy, function], 2, 3, True
    yield 'hidden-call', [user, assistant, other, user], 2, 4, True
    yield 'visible-prefix-repeat', [user, batch, tool, tool], 2, 4, False
    yield 'visible-prefix-mix', [user, batch, tool, plain], 2, 4, False
    yield 'visible-prefix-legacy', [legacy, dict(function, name=None), user], 1, 3, False
    yield 'not-enough-positions', [user, batch, tool], 1, 2, False
    yield 'next-page-too-late', [assistant, user, tool], 0, 2, False
    yield 'native-bad-id', [*source[:4], other, source[5]], 2, 6, False
