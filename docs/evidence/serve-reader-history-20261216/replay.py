"""Exercise the SDK readers with archived native responses over in-process transports."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def samples(root):
    import importlib.util
    path = root/'docs/evidence/serve-reader-formats-20261216/replay.py'
    spec = importlib.util.spec_from_file_location('receipts', path)
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    origin = driver.samples(root)['background-tool.pattern']
    tools = origin['request'].pop('tools')
    add = dict(id='declared',type='additional_tools',role='developer',tools=tools)
    marker = deepcopy(add)
    marker['tools'][0]['description'] = 'private-catalog-marker'
    previous = deepcopy(add)
    previous['id'] = 'prior'
    previous['tools'][0]['strict'] = False
    seal = dict(type='compaction',id='cmp_a',encrypted_content='fixture-compaction')
    reasoning = dict(type='reasoning',id='rs_a',summary=[],encrypted_content='fixture-reasoning')
    refs = dict(referenced_items=[marker])
    output = {}
    def register(case, inputs, history=None):
        request = dict(origin['request'], input=inputs)
        assert 'private-catalog-marker' not in json.dumps(request)
        output[case] = dict(origin,request=request,history=history)
    register('public', [add,seal])
    register('replace-before', [previous,add,seal])
    register('replace-after', [previous,seal,add])
    register('item', [dict(type='item_reference',id='declared')],refs)
    register('nullable', [dict(type=None,id='declared'),seal],refs)
    register('short', [dict(id='declared'),seal],refs)
    for kind, item in [('compaction',seal),('reasoning',reasoning)]:
        saved = dict(sealed_prefix=dict(encrypted_content=item['encrypted_content'],items=[marker]))
        register(kind, [item],saved)
    return output


def run(config, root, package):
    payload = json.dumps(samples(root)).encode()
    source = package / 'tools/serve_responses'
    def execute(name):
        sdk = config['sdks'][name]
        cmd = ([config['node'], HERE/'sdk.mjs', sdk, source] if name.startswith('node-')
               else [sdk, '-IBWignore', HERE/'sdk.py', source])
        result = subprocess.run(cmd, input=payload, timeout=70, capture_output=True)
        if result.returncode:
            print(name, result.stderr.decode()[-1100:], file=sys.stderr)
            return {'error':result.returncode}
        return json.loads(result.stdout)
    names = sorted(config['sdks'])
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = dict(zip(names,pool.map(execute,names)))
    return dict(network=False,payload=hashlib.sha256(payload).hexdigest(),results=rows)


if __name__=='__main__':
    print(json.dumps(run(json.loads(Path(sys.argv[1]).read_bytes()), HERE.parents[1], HERE/'client'),indent=2))
