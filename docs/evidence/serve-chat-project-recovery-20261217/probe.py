"""Stop at durable write boundaries. Use the real application and a recorded transport."""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.examples import response_project_receipt as api
from tools.examples.test_response_project_receipt import RecordedChat

EXIT = 74


def log(item):
    print(json.dumps(item), flush=True)


def child(root, action, stop):
    client = RecordedChat()
    client.reject = action == 'missing'
    job = api.ChatReleaseLookup(root, client.api, **client.options)
    save, read, exchange = api._save, api._read_revision, client.open

    def event(label):
        log(label)
        if label == stop:
            # No cleanup or exception unwinding. A new interpreter must recover.
            os._exit(EXIT)

    def write(path,value):
        save(path,value)
        event(path.name)

    def read_one(intent):
        source=read(intent)
        assert source['publication_revision']==792 and source['sha256']==client.options['sha256']
        event('read')
        return source

    def send(request,timeout):
        try:
            wire=exchange(request,timeout)
        except Exception:
            if client.calls:
                event(client.calls[-1][0])
            raise
        name,key=client.calls[-1]
        intent=api._load(root/'intent')
        assert key == (intent['call']['key'] if name.startswith('tool') else intent['answer_key'])
        assert intent['call']['key'] != intent['answer_key']
        if name==stop:
            assert wire.read() and wire.status==200
        event(name)
        return wire

    with patch.object(api, '_save', write), patch.object(api, '_read_revision', read_one), \
            patch.object(client, 'open', send):
        try:
            run = job.start if action=='start' else job.resume
            proof = run(capabilities=client.caps)
        except api.UnresolvedRead:
            event('unresolved')
        except api.chat_client.RemoteError as error:
            assert error.status==409 and error.code=='stored_write_outcome_unknown'
            event('unknown')
        except BlockingIOError:
            event('busy')
        else:
            assert proof['sha256']==client.options['sha256']
            assert proof['publication_revision']==792 and proof['citation'].endswith(':L4-L6]')
            log(proof)


def collect():
    rows={}
    def run(action, stop='none'):
        r = subprocess.run([sys.executable,'-IB',__file__,root,action,stop],
                           cwd=ROOT,capture_output=True,text=True,timeout=12)
        assert r.returncode==(0 if stop=='none' else EXIT),r.stderr
        stages=[json.loads(line) for line in r.stdout.splitlines()]
        return dict(action=action,exit=r.returncode,events=stages)
    for cut in ('intent','tool-first','claim','read','result','answer-first','final','both','lock'):
        with tempfile.TemporaryDirectory(dir=ROOT/'build') as tmp:
            root=Path(tmp)/'job'
            rows[cut]=events=[run('start','tool-first' if cut in ('both','lock') else cut)]
            if cut=='both':
                events.append(run('resume','answer-first'))
            if cut=='lock':
                with api.store.lock(root/'intent'):
                    events.append(run('resume'))
            for _ in range(2):
                events.append(run('missing' if cut in ('intent','result') else 'resume'))
    return dict(arch=platform.machine(),model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
                native_python=sys.version.split()[0],model_starts=0,live_requests=0,scenarios=rows)


if __name__=='__main__':
    if len(sys.argv)==1:
        print(json.dumps(collect(),indent=2))
    else:
        child(Path(sys.argv[1]),*sys.argv[2:])
