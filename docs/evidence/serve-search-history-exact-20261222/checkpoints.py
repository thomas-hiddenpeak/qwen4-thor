"""Compare prior and current reader checkpoints using original numeric histories."""
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys


def inputs():
    for route, key, name in [('conversation', 'conversation', 'conv_a'),
                             ('previous', 'previous_response_id', 'resp_a')]:
        origin = {key: name}
        for kind in ('floor', 'lt', 'in'):
            for spelling, value in [('prior', '0.7'), ('exact', '0.70000000000000001')]:
                spec = dict(type='file_search', vector_store_ids=['vs_a'])
                if kind == 'floor':
                    spec['ranking_options'] = dict(score_threshold='value')
                else:
                    spec['filters'] = dict(type=kind, key='rank', value=['value'] if kind == 'in' else 'value')
                item = dict(type='additional_tools', role='developer', id='a', tools=[spec])
                history = dict(inherited=dict(origin, items=[item]))
                context = dict(conversation=dict(id=name)) if key == 'conversation' else origin
                entry = dict(request=dict(origin, input='read', stream=True, store=True),
                             event=dict(type='response.created', response=dict(id='resp_test', **context),
                                        sequence_number=0), toolHistory=history)
                # Avoid replacing the field name "value".
                raw = json.dumps(entry).replace(': "value"', ': '+value).replace('["value"]', '['+value+']')
                assert value in raw
                yield '/'.join((route, kind, spelling)), raw


def variants():
    for key, line in inputs():
        if not key.endswith('/exact'):
            continue
        for value in ('70000000000000001e-17', '7.0000000000000001E-1', '7.0000000000000001e-11',
                      '-70000000000000001e-17', '0.700000000000000010',
                      '0.00000070000000000000001', '0.0000070000000000000001', '7.0000000000000001E+30'):
            if '/floor/' in key and not 0 <= Decimal(value) <= 1:
                continue
            yield key+'/'+value, line.replace('0.70000000000000001', value)


def run(rows):
    from tools.serve_responses import stream_client as r
    auth = dict(key=bytes(range(32)), scope='test/file')
    results = {}
    for key, line in rows.items():
        row = json.loads(line, parse_float=Decimal)
        kwargs = dict(request=row['request'], tool_history=row['toolHistory'])
        cursor = r.ResponseStreamCursor()
        try:
            r.read_response_terminal([row['event']], cursor=cursor, **kwargs)
            raise AssertionError(key)
        except r.ResponseStreamProtocolError as exc:
            assert 'before a terminal' in str(exc), (key, str(exc))
        token = cursor.checkpoint(**auth)
        restore = r.ResponseStreamCursor.from_checkpoint(token, response_id='resp_test', **auth)
        for changed in (False, True):
            if changed:
                original = key.split('/')[-1] if key.count('/') == 3 else '0.70000000000000001'
                replacement = line.replace(original, '0.70000000000000002')
                if replacement == line:
                    replacement = line.replace('0.7', '0.8')
                kwargs['tool_history'] = json.loads(replacement, parse_float=Decimal)['toolHistory']
            try:
                r.read_response_terminal([], cursor=restore, **kwargs)
                raise AssertionError(key)
            except r.ResponseStreamProtocolError as exc:
                assert ('changed on resume' if changed else 'before a terminal') in str(exc), (key, str(exc))
            assert restore.sequence_number == 0 and not restore.terminal and restore.checkpoint(**auth) == token
        results[key] = sha256(token.encode()).hexdigest()
    return results


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    here = Path(__file__).resolve().parent
    if sys.argv[1] == 'reader':
        sys.path.insert(0, str(Path(sys.argv[2]).resolve()))
        print(json.dumps(run(json.load(sys.stdin))))
    else:
        root = Path(sys.argv[1])
        for side in ('old', 'new'):
            payload = json.dumps({k: v for k, v in inputs() if side == 'new' or k.endswith('/prior')}).encode()
            python = json.loads(subprocess.check_output([sys.executable, '-IB', __file__, 'reader', root/side],
                                                        input=payload, timeout=15))
            node = json.loads(subprocess.check_output(['node', here/'checkpoints.mjs', root/side],
                                                      input=payload, timeout=15))
            assert node == python, side
            if side == 'old':
                previous = python
            else:
                assert previous.items() <= python.items()
                extra = json.dumps(dict(variants())).encode()
                compare = json.loads(subprocess.check_output([sys.executable, '-IB', __file__, 'reader', root/side],
                                                             input=extra, timeout=15))
                node = json.loads(subprocess.check_output(['node', here/'checkpoints.mjs', root/side],
                                                          input=extra, timeout=15))
                assert node == compare
                print(json.dumps(dict(previous=previous, current=python, spellings=compare), indent=2))
