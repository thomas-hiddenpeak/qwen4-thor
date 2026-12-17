"""Compare just the affected Responses selector classes on create and count."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from hashlib import sha256

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-responses-generation-graph-20261217'
sys.path.insert(0, str(PREVIOUS))
from rows import encode
import names
import selection


def prior():
    data = json.loads(gzip.decompress((PREVIOUS/'observations.json.gz').read_bytes()))
    result = {}
    for mod in (names, selection):
        for key, record in mod.rows():
            if key.endswith(('name-allowed-empty','selector-whitelist-empty')):
                item = data[mod.__name__][key]
                assert item['sha'] == sha256(encode(record).encode()).hexdigest()
                result[key] = (record, item)
    assert len(result) == 4
    return result


def extra():
    fn = dict(type='function', name='read')
    mcp = dict(type='mcp', server_label='missing')
    allowed = dict(type='allowed_tools', mode='auto', tools=[fn])
    for label, choice in [('no-tools', dict(type='allowed_tools',mode='required')),
            ('null-tools',dict(allowed, tools=None)), ('bad-array',dict(allowed, tools='bad')),
            ('no-mode',dict(type='allowed_tools', tools=[fn])), ('bad-mode',dict(allowed, mode='all')),
            ('required-empty',dict(allowed,mode='required',tools=[])),
            ('oversize',dict(allowed, tools=[fn]*129)),
            ('unknown-server',mcp), ('mixed-unknown',dict(allowed,tools=[fn,mcp])),
            ('selected',dict(allowed,mode='required')), ('all',allowed),
            ('bad-key', dict(allowed, private='not-a-key')), ('dup',dict(allowed,tools=[fn,fn]))]:
        for count in [False, True]:
            yield ('count-' if count else 'create-') + label, dict(count=count,beta=False,
                body=dict(input='q',tools=[dict(fn,strict=True)],tool_choice=choice))


def run(phase):
    w = HERE.parents[2]/'build'/HERE.name
    exe = w/phase
    source = PREVIOUS/'recheck-build.json' if phase=='before' else w/'build.json'
    expected = json.loads(source.read_bytes())
    assert sha256(exe.read_bytes()).hexdigest() == (expected['sha256'] if phase=='before' else expected['trial'])
    inputs = dict(extra())
    if phase == 'trial':
        inputs.update({k:row for k,(row,_) in prior().items()})
    path = Path(tempfile.mkdtemp(dir=w,prefix=phase+'-objects-'))
    process = subprocess.run([exe,path/'objects'],input=''.join(encode(x)+'\n' for x in inputs.values()),
                             capture_output=True,text=True,timeout=50)
    assert process.returncode == 0 and not process.stderr
    results = {k:dict(sha=sha256(encode(row).encode()).hexdigest(),native=json.loads(out))
               for (k,row),out in zip(inputs.items(),process.stdout.splitlines(),strict=True)}
    (w/(phase+'.json')).open('x').write(json.dumps(results,indent=2)+'\n')
    for key, result in results.items():
        if key.startswith('create-'):
            print(key,*(result['native'][k] for k in ('status','code','param')))
    print(len(results))

if __name__ == '__main__':
    run(sys.argv[1])
