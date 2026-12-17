"""Exercise version handoff on copies of a private, closed native Chat store."""
from contextlib import contextmanager
import gzip
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import time

w = Path(__file__).resolve().parent
root = w.parents[1]
assert w.parent == root/'build' and __debug__
os.umask(0o077)
sys.path.insert(0,str(root))
from tools.serve_audit.refresh_release_handoff import verify_registration

stage = root/'docs/evidence/serve-combined-delivery-20261217'
records = json.load(gzip.open(root/'docs/evidence/serve-chat-history-guard-20261217/wire.json.gz'))
pub = json.loads((stage/'issued.json').read_bytes())['publication']
host = Path('/home/rm01/models/dev/qwen4-thor/build')
verify_registration(host,pub,stopped_handoff=True)
assert pub['desired']=='STOPPED' and pub['publication_revision']==794
target = w/'private'
target.mkdir()
results = []
base = '/v1/chat/completions/'
legacy = 'chatcmpl-legacy'
fresh = 'chatcmpl-current'
previous = None
now = int(time.time())


def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def tree(path):
    return {str(p.relative_to(path)):sha(p) for p in path.rglob('*') if p.is_file()}


@contextmanager
def step(role):
    global previous
    engine = w/role
    ident = json.loads((w/(role+'-link.json')).read_bytes())
    assert sha(engine)==ident['binary']
    store = target/str(len(results))
    if previous:
        shutil.copytree(previous,store)
    else:
        store.mkdir()
    assert not any(p.is_symlink() for p in store.rglob('*'))
    row = dict(role=role,binary=sha(engine),before=tree(store),calls=[])
    assert row['before']==(results[-1]['after'] if results else {})
    results.append(row)
    with (w/(str(len(results))+'-stderr.log')).open('xb') as err, subprocess.Popen(
            [engine,store],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err) as child:
        def send(label, method, cid, *, owner='a', messages=False, condition='', change='',
                 key='', lookup=False, saved=None):
            args = dict(method=method,owner='client:'+owner)
            if saved:
                data = json.loads(records['create-'+saved+'.request'])
                answer = json.loads(records['create-'+saved+'.wire'])
                args.update(prompt=dict(data,request_id=cid),completion=dict(answer,id=cid,created=now))
            else:
                url = base+cid+('/messages' if messages else '')
                if condition:
                    url += '?q4t_history_id='+condition
                args.update(target=url,key=key)
                if change:
                    mutation = dict(metadata={'test':change})
                    if lookup:
                        mutation['q4t_replay_only']=True
                    args['body'] = json.dumps(mutation,separators=(',',':'))
            child.stdin.write((json.dumps(args)+'\n').encode())
            child.stdin.flush()
            assert select.select([child.stdout],[],[],8)[0],label
            raw = child.stdout.readline().decode().rstrip('\n')
            code,error,tag,reply = raw.split('\t',3)
            observed = dict(name=label,args=args,status=int(code),error=error,tag=tag,body=json.loads(reply))
            row['calls'].append(observed)
            print(label, code, error or '-', 'tagged' if tag else '-', flush=True)
            return tag
        try:
            yield send
        finally:
            child.stdin.close()
            row['exit'] = child.wait(timeout=12)
            assert row['exit']==0 and not child.stdout.read()
    previous = store
    row['after']=tree(store)
    (w/('stage-'+str(len(results))+'.json')).write_text(json.dumps(row)+'\n')


with step('primary') as send:
    send('old-save','SAVE',legacy,saved='a')
    send('old-edit','POST',legacy,change='old',key='old-key')
    send('old-read','GET',legacy)
    send('old-page','GET',legacy,messages=True)
with step('current') as send:
    send('legacy-read','GET',legacy)
    send('legacy-page','GET',legacy,messages=True)
    send('legacy-foreign','GET',legacy,owner='b')
    send('legacy-lookup','POST',legacy,change='old',key='old-key',lookup=True)
    send('new-save','SAVE',fresh,saved='a')
    tag = send('new-read','GET',fresh)
    assert tag
    send('legacy-condition','GET',legacy,condition=tag)
    send('legacy-erase','DELETE',legacy,condition=tag)
    send('new-page','GET',fresh,messages=True,condition=tag)
    send('new-edit','POST',fresh,change='first',key='fresh-key',condition=tag)
    send('new-read-after-edit','GET',fresh,condition=tag)
with step('fallback') as send:
    send('rollback-legacy','GET',legacy)
    send('rollback-read','GET',fresh)
    send('rollback-page','GET',fresh,messages=True)
    send('rollback-foreign','GET',fresh,owner='b')
    send('rollback-condition','GET',fresh,condition=tag)
    send('rollback-edit-condition','POST',fresh,change='must-not-apply',condition=tag)
    send('rollback-erase-condition','DELETE',fresh,condition=tag)
    send('rollback-intact','GET',fresh)
    send('rollback-edit','POST',fresh,change='rollback')
    send('rollback-current','GET',fresh)
with step('current') as send:
    send('resumed-read','GET',fresh,condition=tag)
    send('resumed-page','GET',fresh,messages=True,condition=tag)
    send('resumed-lookup','POST',fresh,change='first',key='fresh-key',lookup=True,condition=tag)
    send('resumed-latest','GET',fresh,condition=tag)
    send('foreign-erase','DELETE',fresh,condition=tag,owner='b')
    send('resumed-erase','DELETE',fresh,condition=tag)
    send('replace','SAVE',fresh,saved='b')
    tag2 = send('replacement','GET',fresh)
    send('stale-lookup','POST',fresh,change='first',key='fresh-key',lookup=True,condition=tag)
    send('stale-erase','DELETE',fresh,condition=tag)
    send('replacement-intact','GET',fresh,condition=tag2)
    send('replacement-page','GET',fresh,messages=True,condition=tag2)
    send('legacy-intact','GET',legacy)
verify_registration(host,pub,stopped_handoff=True)
(w/'observations.json').write_text(json.dumps(results)+'\n')
