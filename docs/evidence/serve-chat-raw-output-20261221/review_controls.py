"""Regression controls for the first reviewed candidate. Use the same frozen envelope."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def review_rows(post):
    rows = {}
    for source in ('prompt-0','unparsed-0'):
        for fmt in ('json','sse'):
            row = deepcopy(post[f'{source}-stop-plain-{fmt}'])
            del row['request']['model']
            rows[f'{source}-omitted-{fmt}'] = row
    for source in ('prompt-0','prompt-3','unparsed-0','unparsed-8'):
        for original, key in (('reasoning','reasoning'),('alias','reasoning_content')):
            for mode in ('plain','create','lookup'):
                for fmt in ('json','sse'):
                    name = f'{source}-{original}-{mode}-{fmt}'
                    row = deepcopy(post[name])
                    assert row['wire'].count('"secret"')==1
                    row['wire'] = row['wire'].replace('"secret"','""')
                    rows[name] = row
            name = f'{source}-{original}-prefix'
            row = deepcopy(post[f'{source}-stop-lookup-sse'])
            before = json.loads(row['prefix'].split('\n\n')[1].removeprefix('data: '))
            before['choices'][0]['delta'] = {key:''}
            row['prefix'] += 'data: '+json.dumps(before)+'\n\n'
            rows[name] = row
    assert len(rows)==60
    return rows


def collect_review(home, paths, caps, post):
    data = json.dumps(dict(caps=caps,rows=review_rows(post))).encode()
    cmds = {'python':[sys.executable,'-IB',HERE/'send.py',home]}
    for k in ('node-6.34.0','node-7.47.0'):
        cmds[k]=['node',HERE/'send.mjs',home,paths[k],k]
    return {k:json.loads(subprocess.check_output(cmd,input=data,timeout=60)) for k,cmd in cmds.items()}


def check_review(data, post, text):
    rows = review_rows(post)
    for side in ('first','final'):
        result = data[side]
        assert set(result)=={'python','node-6.34.0','node-7.47.0'}
        for tag, values in result.items():
            assert values.keys()==rows.keys()
            for k, row in rows.items():
                missing = '-omitted-' in k
                sent = [] if missing and (side=='final' or tag!='python') else [row['mode']]
                lost = not missing and side=='first' and not k.endswith('-json')
                outcome = ['stop',dict(role='assistant',content=text)] if lost else 'invalid'
                assert values[k]==[sent,outcome],(side,tag,k,values[k])
    print(3*len(rows),'review pairs')
