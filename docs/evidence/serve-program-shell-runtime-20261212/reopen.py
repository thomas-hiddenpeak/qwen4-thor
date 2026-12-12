"""Read the first process's completed and cancelled resources through the new native service."""
import gzip
import hashlib
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import ssl
import subprocess

from acceptance import events, DELTA, DONE, LIMIT

HERE = Path(__file__).resolve().parent


def run(prior, port, ca, keys, sdks, dest):
    context = ssl.create_default_context(cafile=ca)
    def original(label):
        return gzip.decompress((prior / (label + '.wire.gz')).read_bytes())

    stored = json.loads(original('stored'))
    cancelled = json.loads(original('cancelled'))
    raw = original('live')
    observed = events(raw)
    terminal = observed[-1]['response']
    assert terminal == stored and cancelled['status'] == 'cancelled'
    requests = {}
    def retrieve(label, identifier, query, wanted, role='alpha', status=200):
        conn = HTTPSConnection('127.0.0.1',port,context=context,timeout=35)
        try:
            conn.request('GET','/v1/responses/'+identifier+query,
                         headers={'Authorization':'Bearer '+keys[role]})
            response = conn.getresponse()
            data = response.read(LIMIT)
            (dest / (label+'.wire.gz')).write_bytes(gzip.compress(data,mtime=0))
            assert response.status==status and len(data)<LIMIT
            if wanted is not None:
                assert data == wanted, label
            requests[label] = hashlib.sha256(data).hexdigest()
        finally:
            conn.close()
    retrieve('stored',stored['id'],'',original('stored'))
    retrieve('cancelled',cancelled['id'],'',original('cancelled'))
    retrieve('replay',stored['id'],'?stream=true&include_obfuscation=false',raw)
    retrieve('cancel-replay',cancelled['id'],'?stream=true&include_obfuscation=false',
             original('cancel-replay'))
    retrieve('foreign',stored['id'],'',None,role='beta',status=404)
    expected = [e for e in observed if e['type'] in (DELTA,DONE)]
    readers = {}
    for label,runtime in sdks['sdks'].items():
        script = HERE / ('reader.mjs' if label.startswith('node-') else 'reader.py')
        command = ([sdks['node'],script] if label.startswith('node-') else [runtime,'-B',script])
        plan = dict(base=f'https://127.0.0.1:{port}/v1',id=stored['id'],ca=str(ca),sdk=runtime)
        env = dict(os.environ,Q4T_SHELL_TEST_KEY=keys['alpha'],NODE_EXTRA_CA_CERTS=str(ca),NO_PROXY='127.0.0.1')
        result = subprocess.run(command,input=json.dumps(plan),text=True,capture_output=True,
                                env=env,timeout=55)
        if result.returncode:
            raise RuntimeError(label+': '+result.stderr[-1200:].replace(keys['alpha'],'<key>'))
        row = json.loads(result.stdout)
        assert row['id']==stored['id'] and row['events']==expected
        assert row['program']==stored['output'][0]['call_id'] and row['count']==len(observed)
        readers[label]=row
    (dest/'readers.json').write_text(json.dumps(readers,indent=2)+'\n')
    return dict(stored=stored['id'],cancelled=cancelled['id'],requests=requests,
                readers=list(readers),generated_responses=0)
