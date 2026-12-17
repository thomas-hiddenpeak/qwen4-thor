from pathlib import Path
import json,sys,hashlib
w=Path(__file__).resolve().parent
base=w.parents[1]/'.q4t-work'/w.name
read=lambda p:json.loads(p.read_bytes())
rows={}
for i in ('','2'):
    live=read(base/('sdk-lease'+i)/'exit.json')
    folder=w/('transport'+i)
    if not i:
        assert live['status']=='COMMAND_FAILED' and 'ModuleNotFoundError' in (folder/'python-3.42.1.log').read_text()
        checks={name:read(folder/(name+'.log')) for name in ('python-2.8.1','python-2.33.0')}
    else:
        assert live['status']=='COMPLETED' and read(folder/'check.json')['closed']
        checks=read(folder/'check.json')['checks']
    objects=[read(p)['record'] for p in (folder/'shared/objects').glob('*.json') if not p.name.startswith('.')]
    ids={r['id'] for r in objects if r['id'].startswith(('file_','upload_','part_'))}
    assert len(ids)==len(checks)*3 and ids=={j for r in checks.values() for j in r['ids']}
    assert len([r for r in objects if r['id'].startswith('storedkey_')])==len(ids)
    for key,entry in checks.items():
        file,upload,part=entry['ids']
        state=next(r['data'] for r in objects if r['id']==upload)
        assert state['parts']==[part] and state['received_bytes']==9
        entry.update(parts=state['parts'],received=state['received_bytes'])
    rows.update(checks)
assert len(rows)==6
print(len(rows),sum(len(r['events']) for r in rows.values()))
(w/'sdk.json').write_text(json.dumps(rows,indent=2)+'\n')
