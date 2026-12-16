"""Run installed clients against the actual socketpair frames without networking."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess

w = Path(__file__).resolve().parent
paths = json.loads((w/'paths.json').read_bytes())
inputs = {}
cases = []
for status in (504,):
    for phase in ('after',):
        name=f'{status}-{phase}'
        raw, = w.glob('timeout-scratch-*/'+name)
        wire=raw.read_bytes().decode()
        headers,body=wire.split('\r\n\r\n')
        lines=headers.split('\r\n')
        assert int(lines[0].split()[1])==status
        fields={k.lower():v for k,v in (l.split(': ',1) for l in lines[1:])}
        assert len(fields)==len(lines)-1 and int(fields['content-length'])==len(body.encode())
        inputs[name]=wire
        for stream in (False,True):
            cases.append(dict(name=name+('-stream' if stream else '-json'),status=status,
                              body=body,headers=fields,stream=stream))
assert len(inputs)==1 and len(cases)==2
def run(label):
    location=paths['sdks'][label]
    args=([location,'-IB',w/'sdk.py'] if label.startswith('python-') else
          [paths['node'],w/'sdk.mjs',location])
    result=subprocess.run(args,input=json.dumps(cases),text=True,capture_output=True,timeout=30)
    (w/(label+'-timeout.log')).write_text(result.stderr)
    result.check_returncode()
    data=json.loads(result.stdout)
    assert data['sdk']==label
    (w/(label+'-timeout.json')).write_text(json.dumps(data,indent=2)+'\n')
    return data
with ThreadPoolExecutor(6) as pool:
    rows=list(pool.map(run,paths['sdks']))
(w/'timeout-replay.json').write_text(json.dumps(dict(wire=inputs,clients=rows),indent=2)+'\n')
for row in rows:
    print(row['sdk'],len(row['outcomes']),[len(r['attempts']) for r in row['outcomes']])
