"""Same citation at opposite sides of the UTF-8 character boundary."""
import copy
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check import records, run, digest


def pairs():
    _, base, origin = next(row for row in records() if row[0] == 'file-hidden')
    for name, pos, count in [('visible', 75, 228), ('early', 74, 226)]:
        row = copy.deepcopy(base)
        e = row['events']
        result = row['response']
        result['id'] = 'resp_' + digest(name)[:32]
        for event in e:
            if 'response' in event:
                event['response']['id'] = result['id']
        old = e[77]['text']
        assert e[10]['delta'] == 'answer'
        e[10]['delta'] = '回答文本内容'
        text = old.replace('answer', e[10]['delta'], 1)
        assert len(text) == len(old) == 230
        e[77]['text'] = text
        e[78]['part']['text'] = text
        e[79]['item']['content'][0]['text'] = text
        result['output'][1]['content'][0]['text'] = text
        e[-1]['response'] = copy.deepcopy(result)
        e.insert(pos, e.pop(76))
        for i, event in enumerate(e):
            event['sequence_number'] = i
        prefix = ''.join(v['delta'] for v in e[:pos] if v['type'] == 'response.output_text.delta')
        edge = e[pos]['annotation']['index']
        assert edge == 227 and len(prefix) == count and len(prefix.encode()) > edge
        yield name, row, dict(source=origin['original'], characters=count, bytes=len(prefix.encode()),
                              index=edge, changed=pos)


def cases():
    return {name:dict(original=name == 'visible', count=len(row['events']),
                      kinds=[i['type'] for i in row['response']['output']],
                      id=row['response']['id'], status='completed')
            for name, row, _ in pairs()}


if __name__ == '__main__':
    folder = HERE/'citations'
    folder.mkdir(mode=0o700)
    data = ''.join(json.dumps(row, ensure_ascii=False) + '\n' for _,row,_ in pairs())
    ids = subprocess.check_output([sys.argv[1], folder/'objects'], input=data.encode(), timeout=30)
    assert ids.decode().splitlines() == [case['id'] for case in cases().values()]
    (folder/'cases.json').write_text(json.dumps(cases(), indent=2) + '\n')
    for key in ('before', 'after'):
        result = run(HERE/key, source=pairs)
        assert result['visible']['full'] == 200
        assert result['early']['full'] == (200 if key == 'before' else 503)
        (HERE/('citations-'+key+'.json')).write_text(json.dumps(result,indent=2)+'\n')
        print(key, [(n,v['characters'],v['full']) for n,v in result.items()])
