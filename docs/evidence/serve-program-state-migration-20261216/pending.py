"""Run independent VM probes in a single disposable store. Never use a live registry."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

STEPS = [
    ('issued', 'legacy', 'start'),
    ('candidate', 'legacy', 'v1'),
    ('issued', 'legacy.done', 'replay'),
    ('candidate', 'legacy.done', 'replay'),
    ('candidate', 'new', 'start'),
    ('issued', 'new', 'reject'),
    ('candidate', 'new', 'v2'),
    ('candidate', 'new.done', 'replay'),
    ('issued', 'legacy.done', 'replay'),
]
EXPECTED = {'start': 'pending read n=7 calls=1', 'replay': 'complete emitted=0',
            'reject': '400 invalid_program_state emitted=0',
            'v1': 'pending emitted=0 invalid=400 final=undefined:42 calls=0',
            'v2': 'pending emitted=0 invalid=400 final=function:42 calls=0'}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(work):
    assert work.is_absolute() and 'build' in work.parts
    for name in ('issued','candidate'):
        assert sha(work/name) == json.loads((work/(name+'-build.json')).read_bytes())['sha256']
    with tempfile.TemporaryDirectory(dir=work, prefix='keys-') as private:
        base = Path(private)
        for name, label, mode in STEPS:
            path = base/label
            prior = sha(path) if mode != 'start' else None
            proc = subprocess.run([work/name,base/'objects',path,mode],cwd=work,
                                  text=True, capture_output=True,timeout=20)
            assert proc.returncode == 0 and proc.stdout.strip() == EXPECTED[mode] and not proc.stderr, (
                name,label,mode,proc.returncode,proc.stdout,proc.stderr[:300])
            if prior:
                assert sha(path)==prior
            final = mode in ('v1','v2')
            result = base/(label+'.done') if final else path
            items = json.loads(result.read_bytes())
            if final:
                assert items[:2] == json.loads(path.read_bytes())
                assert items[2]['call_id'] == items[1]['call_id']
                assert items[3]['call_id'] == items[0]['call_id']
            print(json.dumps(dict(binary=name, label=label, mode=mode, status=proc.returncode,
                                  observation=proc.stdout.strip(), previous=prior, result=sha(result))),
                  flush=True)
    assert not base.exists()


if __name__=='__main__':
    run(Path(sys.argv[1]).resolve())
