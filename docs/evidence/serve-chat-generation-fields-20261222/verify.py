"""Check projected Chat integers in complete, streamed and recovered replies."""
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import gzip
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-chat-citation-offsets-20261222'
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
READS = ('reply','sse')


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix=='.gz' else p.read_bytes())


def packages():
    previous, current = [read(d/'readback.json') for d in (PREV,HERE)]
    assert current['previous_archive_sha256']==previous['final_archive_sha256']!=current['final_archive_sha256']
    assert previous['files'].keys()==current['files'].keys() and len(current['files'])==8
    assert sorted(k for k,v in current['files'].items() if previous['files'][k]!=v)==sorted(current['changed'])==[
        'tools/examples/chat_client.py',
        'tools/examples/js/chat_client.mjs',
        'tools/serve_responses/stream_client.mjs',
        'tools/serve_responses/stream_client.py']
    for p,h in current['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest()==h, p


def reference():
    module = runpy.run_path(str(HERE/'cases.py'))
    plan = dict(module['cases']())
    assert len(plan)==207
    assert sha256(json.dumps(plan).encode()).hexdigest()=='c59170fd25c7287180c0c55748e1468a508af7d26bea19b7feace65db7a0bf1c'
    tool = read(module['SOURCE'])['choices'][0]['message']['tool_calls']
    groups = set()
    for name,row in plan.items():
        family,path,variant = name.split('/')
        groups.add((family,path))
        if family=='tool':
            assert row['tool']==tool
        assert (row['reply'] is None)==(path=='tool_index')
        events = [json.loads(line[6:],parse_float=Decimal) for line in row['sse'].splitlines()
                  if line.startswith('data: {')]
        assert len(events)==4 and row['sse'].endswith('data: [DONE]\n\n')
        if path=='tool_index':
            field = events[1]['choices'][0]['delta']['tool_calls'][0]['index']
        else:
            data = json.loads(row['reply'],parse_float=Decimal)
            field = data
            for k in path.split('.'):
                field = field[int(k)] if k.isdigit() else field[k]
        valid = type(field) in (int,Decimal) and field==int(field) and 0<=field<2**53
        assert valid==(variant in ('canonical','decimal','exponent','signed','large-zero')),name
    assert len(groups)==32
    return plan


def accepts(name,path,py,old):
    family,key,variant = name.split('/')
    valid = variant in ('canonical','decimal','exponent','signed','large-zero')
    if not old:
        return valid
    if py:
        if path=='metadata':
            return variant=='canonical'
        prior = key=='created' or family=='ledger' and not key.startswith('usage.q4t_')
        return valid and (prior or variant=='canonical')
    if path=='metadata':
        # Old Node SDK projection rounded a tiny negative term to zero and
        # a tiny addition to a positive integer back to that same integer.
        zero = key in {'choices.0.index','usage.completion_tokens_details.rejected_prediction_tokens',
                       'usage.prompt_tokens_details.cached_tokens','q4t_moderation_usage.model_steps'}
        return valid or variant=='tiny' or variant=='rounded' and not zero
    return valid


def check(side,plan):
    data = read(HERE/(side+'.json.gz'))
    assert set(data)==set(TAGS)
    totals = Counter()
    for tag in TAGS:
        py = tag.startswith('python-')
        modes = ['sync','asynchronous'] if py else ['node']
        assert set(data[tag])=={'tag',*modes} and data[tag]['tag']==tag
        for mode in modes:
            cases = data[tag][mode]
            assert cases.keys()==plan.keys()
            for name,paths in cases.items():
                want = set(READS if mode!='asynchronous' else ())
                if plan[name]['reply'] is None:
                    want.discard('reply')
                else:
                    want.add('metadata')
                assert set(paths)==want,(tag,mode,name,paths)
                for path,result in paths.items():
                    assert result is True or type(result) is str and result
                    okay = result is True
                    assert okay==accepts(name,path,py,side=='old'),(tag,mode,name,path,result)
                    totals[path]+=1
                    target = accepts(name,path,py,False)
                    if okay:
                        totals['accepted']+=1
                    if okay!=target:
                        totals[path+('_false_accept' if okay else '_false_reject')]+=1
    wanted = dict(reply=1188,sse=1242,metadata=1980,accepted=2252)
    if side=='old':
        wanted.update(reply_false_reject=152,sse_false_reject=168,metadata_false_reject=560,
                      metadata_false_accept=62,accepted=1434)
    assert totals==wanted, totals
    print(side,totals)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    plan = reference()
    for side in ('old','new'):
        check(side,plan)
    assert read(HERE/'adjacent.json.gz')==read(PREV/'new.json.gz')
    print('unchanged citation checks',750+250)
