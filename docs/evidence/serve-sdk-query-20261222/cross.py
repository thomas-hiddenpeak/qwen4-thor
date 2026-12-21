"""Cross-check the extracted pair plus source helpers against earlier SDK controls."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile


def compare(root, sdk, directory):
    paths = json.loads(sdk.read_bytes())
    evidence = root/'docs/evidence'
    selectors = evidence/'serve-response-selector-headers-20261221'
    evaluations = evidence/'serve-eval-wire-20261220'
    prior = runpy.run_path(str(selectors/'verify.py'))
    env = {k:v for k,v in os.environ.items() if not k.startswith(('OPENAI_','AZURE_OPENAI_'))}
    source = directory/'new/tools/serve_responses'
    expected = json.loads(gzip.decompress((selectors/'after.json.gz').read_bytes()))
    assert prior['collect'](paths,source)==expected
    print('1224 selector cases preserved')
    # In 3f35892aa the Node writer began rejecting the dot path before
    # header checks. Assert the exact earlier error on both sides, keeping
    # the original no-send assertion and the rest of the test intact.
    original = (selectors/'edge.mjs').read_text()
    old = 'assert.match(error.message,/OpenAI-Beta/);'
    new = """if (mode==='dot' && action!=='create') assert.equal(error.message,'Invalid response ID');
        else assert.match(error.message,/OpenAI-Beta/);"""
    assert original.count(old)==1
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        edge = Path(tmp)/'current.mjs'
        edge.write_text(original.replace(old,new))
        records = json.loads((selectors/'edges.json').read_bytes())
        prior['check_edges'](None,source)
        for side in ('old','new'):
            for tag in prior['TAGS']:
                folder = directory/side/'tools/serve_responses'
                if tag.startswith('python-'):
                    cmd = [paths[tag],'-IB',selectors/'edge.py',folder]
                else:
                    first = subprocess.run(['node',selectors/'edge.mjs',folder,paths[tag]],
                                           capture_output=True,timeout=40,env=env)
                    assert first.returncode and b'Invalid response ID' in first.stderr
                    cmd = ['node',edge,folder,paths[tag]]
                assert json.loads(subprocess.check_output(cmd,env=env,timeout=60))==records[tag]['fixed']
            print(side,'84 edge cases, including both earlier ID checks on each Node SDK')

    cases = runpy.run_path(str(evaluations/'cases.py'))
    _, auth = cases['fixtures'](evidence)
    baseline = json.loads(gzip.decompress((evaluations/'observed.json.gz').read_bytes()))
    def identity(tag):
        package = directory/'new'
        if tag.startswith('python-'):
            cmd = [paths[tag],'-IB',evaluations/'identity.py',package]
        else:
            cmd = ['node',evaluations/'identity.mjs',package,paths[tag],tag.split('-')[1]]
        item = json.loads(subprocess.check_output(cmd,input=json.dumps(auth).encode(),timeout=60,env=env))
        assert item==baseline[tag]['identity']['new'], tag
        return sum(len(item[mode]) for mode in ('sync','async_') if mode in item)
    with ThreadPoolExecutor(max_workers=3) as pool:
        count = sum(pool.map(identity,prior['TAGS']))
    assert count==72
    print(count,'Evals authentication cases preserved')


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    compare(*[Path(arg).resolve() for arg in sys.argv[1:]])
