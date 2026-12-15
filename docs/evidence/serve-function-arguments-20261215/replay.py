"""Replay the archived real program turn and controlled changes through the SDKs."""
from pathlib import Path
import json
import runpy
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = runpy.run_path(str(HERE.parent / 'serve-responses-usage-reader-20261215/replay.py'))
VERSIONS = PREVIOUS['VERSIONS']


def cases():
    result = {}
    for label, row in PREVIOUS['dispatch_cases']().items():
        if not label.endswith('/original'):
            continue
        source = json.loads(row['raw'])
        role = label.split('/')[0]
        program, call = source['output']
        original = call['arguments']
        args = json.loads(original)
        assert args == {'path': 'docs/MODEL.md', 'line_count': 3, 'start_line': 1}
        changes = dict(
            original=original,
            equivalent='{"line_count":3.00,"start_line":1e0,"path":"docs/MODEL.md"}',
            malformed=original[:-1],
            array='[' + original + ']',
            duplicate='{"p\\u0061th":"other",' + original[1:],
            missing='{}',
            extra=json.dumps(dict(args, debug=True)),
            path=json.dumps(dict(args, path='docs/STATUS.md')),
            line=json.dumps(dict(args, line_count=4)),
            boolean=json.dumps(dict(args, start_line=True)),
            quoted=json.dumps(dict(args, line_count='3')),
            near_integer=original.replace('"line_count":3', '"line_count":3.00000000000000001'),
        )
        assert len(set(changes.values())) == len(changes)
        for name, value in changes.items():
            call['arguments'] = value
            events = [
                dict(type='response.created', response=dict(id=row['id'])),
                dict(type='response.output_item.added', output_index=0, item=program),
                dict(type='response.output_item.done', output_index=0, item=program),
                dict(type='response.output_item.added', output_index=1, item=call),
                dict(type='response.function_call_arguments.done', output_index=1, item_id=call['id'],
                     name=call['name'], arguments=value),
                dict(type='response.output_item.done', output_index=1, item=call),
                dict(type='response.completed', response=source),
            ]
            frames = ['event: '+item['type']+'\r\ndata: '+json.dumps(dict(item, sequence_number=i))+'\r\n\r\n'
                      for i, item in enumerate(events)]
            for channel, mode, start, text in (
                ('create', 'create', None, ''), ('get', 'direct', None, ''),
                ('sse', 'stream', None, ''.join(frames)), ('suffix', 'stream', 5, frames[-1]),
                ('recover', 'lookup', None, ''.join(frames[:4])),
            ):
                result['/'.join((role, channel, name))] = dict(
                    row, valid=name in ('original', 'equivalent'), mode=mode, start=start, stream=text,
                    raw=row['raw'] if name == 'original' else json.dumps(source))
    return result


if __name__ == '__main__':
    plan, source, target = map(Path, sys.argv[1:])
    result = PREVIOUS['capture'](json.loads(plan.read_bytes()), source.resolve(), cases())
    with target.open('x') as out:
        print(json.dumps(result, separators=(',', ':')), file=out)
    for version, rows in result['results'].items():
        print(version, len(rows), 'accepted', sum(ok for ok, _ in rows.values()))
