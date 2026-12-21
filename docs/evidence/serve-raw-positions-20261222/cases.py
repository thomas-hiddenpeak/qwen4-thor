"""Exercise exact citation and event positions in recorded project file searches."""
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent/'serve-search-history-decimals-20261222'


def cases():
    for key, row in runpy.run_path(str(SOURCE/'cases.py'))['cases']():
        seed, rule, origin, route, mode = key.split('/')
        if rule != 'control' or origin == 'search':
            continue
        annotation = json.loads(row['saved'])['output'][-1]['content'][0]['annotations'][0]
        n = annotation['index']
        changes = [('terminal',14,'index',n)]
        if mode == 'stream':
            changes.extend([('item',13,'index',n), ('part',12,'index',n), ('annotation',10,'index',n),
                            ('output',7,'output_index',1), ('content',9,'content_index',0),
                            ('slot',10,'annotation_index',0), ('tool',2,'output_index',0)])
        for label, seq, field, position in changes:
            prefix = '"'+field+'":'
            old = prefix+str(position)
            variants = [('whole', str(position)+'.0'), ('exponent',str(position)+'0e-1' if position else '0e-1'),
                        ('rounded',str(position)+'.00000000000000001' if position else '1e-400')]
            if not position:
                variants.append(('bad-json','00e-1'))
            if label == 'terminal':
                variants.extend([('integer',str(position)),('shift',str(position-1))])
            for form, token in variants:
                modified = dict(row, valid=form in ('integer','whole','exponent'))
                if label == 'terminal':
                    assert row['saved'].count(old) == 1
                    modified['saved'] = row['saved'].replace(old, prefix+token)
                if mode in ('stream','numeric'):
                    lines = row['wire'].split('\r\n')
                    target = [i for i,s in enumerate(lines) if s.startswith('data: {') and
                              json.loads(s[6:])['sequence_number'] == seq]
                    assert len(target) == 1 and lines[target[0]].count(old) == 1
                    lines[target[0]] = lines[target[0]].replace(old, prefix+token)
                    modified['wire'] = '\r\n'.join(lines)
                yield '/'.join((seed,label,form,origin,route,mode)), modified
