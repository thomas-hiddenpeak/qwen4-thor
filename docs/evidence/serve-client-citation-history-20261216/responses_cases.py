"""Responses SDK validation against an in-memory origin with fixed messages."""
import json
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = Path(__file__).resolve().parent


def scenarios():
    rows = {}
    ref = dict(type='url_citation', url='https://q4t.invalid/proof', title='资料', start_index=1, end_index=2)
    request = dict(model='qwen3.8-flash-next', input='查找', stream=True)
    for mode in ('json', 'legacy', 'sse', 'lookup'):
        for label, url in [('ok', ref['url']), ('limit', 'x:' + '界' * 2730), ('relative', '/docs'),
                           ('control', 'https://q4t.invalid/\n'), ('over', 'x:' + '界' * 2730 + 'a'),
                           ('invalid-scheme', 'user_file:proof'), ('changed', 'doc:a'), ('missing', 'doc:a'),
                           ('owner', 'doc:a'), ('offset', 'doc:a')]:
            if mode not in ('sse', 'lookup') and label in ('changed', 'missing', 'owner'):
                continue
            citation = dict(ref, url=url, end_index=3 if label == 'offset' else 2)
            final = dict(citation, url='doc:b') if label == 'changed' else citation
            part = dict(type='output_text', text='答🌱', annotations=[] if label == 'missing' else [final], logprobs=[])
            item = dict(type='message', id='msg_a', role='assistant', status='completed', content=[part])
            resource = dict(object='response', id='resp_a', status='completed', output=[item])
            if mode in ('sse', 'json'):
                resource['model'] = request['model']
            if mode != 'legacy':
                resource.update(created_at=42, usage=dict(input_tokens=8, output_tokens=2, total_tokens=10,
                                input_tokens_details=dict(cached_tokens=0), output_tokens_details=dict(reasoning_tokens=0)))
            position = dict(output_index=0, content_index=0, item_id='msg_a')
            events = [
                dict(type='response.created', response=dict(id='resp_a')),
                dict(type='response.output_item.added', output_index=0, item=dict(item, status='in_progress', content=[])),
                dict(type='response.content_part.added', **position, part=dict(part, text='', annotations=[])),
                dict(type='response.output_text.delta', **position, delta=part['text'], logprobs=[]),
                dict(type='response.output_text.annotation.added', **dict(position, item_id='msg_b' if label == 'owner' else 'msg_a'),
                     annotation_index=0, annotation=citation),
                dict(type='response.output_text.done', **position, text=part['text'], logprobs=[]),
                dict(type='response.content_part.done', **position, part=part),
                dict(type='response.output_item.done', output_index=0, item=item),
                dict(type='response.completed', response=resource),
            ]
            for i, event in enumerate(events):
                event['sequence_number'] = i
            if mode == 'lookup':
                events = events[4:5]
            stream = ''.join('event: ' + ev['type'] + '\ndata: ' + json.dumps(ev) + '\n\n' for ev in events)
            rows[mode + '-' + label] = dict(mode=mode, stream=stream + 'data: [DONE]\n\n',
                                             request=request, saved=resource)
    return rows


def main(client, config, output):
    data = json.dumps(scenarios()).encode()
    def run(entry):
        name, path = entry
        if name.startswith('node'):
            cmd = [config['node'], HERE/'responses_node.mjs', path, client/'stream_client.mjs']
        else:
            cmd = [path, '-IB', HERE/'responses_python.py', client/'stream_client.py']
        raw = subprocess.check_output(cmd, input=data, timeout=50)
        result = json.loads(raw)
        assert result['version'] == name.split('-', 1)[1]
        return name, result['cases']
    with ThreadPoolExecutor(4) as pool:
        rows = dict(pool.map(run, sorted(config['sdks'].items())))
    output.write_text(json.dumps(rows, indent=2) + '\n')
    for key, cases in rows.items():
        positive = sum(s['ok'] for s in cases.values())
        print(key, len(cases), positive, sum(s['ok'] != k.endswith(('-ok', '-limit')) for k, s in cases.items()))


if __name__ == '__main__':
    main(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_bytes()), Path(sys.argv[3]))
