"""Replay the captured read_project_record values with their live declarations."""
import gzip
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
import compare
from cases import prior


def project():
    business = json.load(gzip.open(prior/'observation.json.gz'))['after']['business']
    records = {r['name']: r['body'] for r in business['requests']}
    tools = records['invoke']['tools']
    later = dict(type='additional_tools', role='developer', tools=records['resume']['tools'])
    call = business['call']
    output, = records['repair']['items']
    bad, = records['bad']['items']
    assert json.loads(output['output']) == business['source']
    assert output['call_id'] == call['call_id'] == bad['call_id']
    assert business['reads'] == 1 and business['quality']
    result = {}
    for key, item in [('ok',output), ('bad',bad)]:
        for mode, history in [('direct', [call,item]),
                              ('implicit', [call,dict(item,call_id=None,name=call['name'],namespace=call['namespace'])]),
                              ('async', [dict(call,**{'async':True}),later,item]),
                              ('changed', [later,call,item])]:
            result[key+'-'+mode] = dict(input=history,tools=tools)
    return result


if __name__ == '__main__':
    def save(label, value):
        with (compare.work/('project-'+label+'.json')).open('x') as f:
            json.dump(value, f)
    native = compare.native(project, reuse=False)
    save('native',native)
    actual = compare.validate(project, explicit=True)
    save('companion',actual)
    for k,r in native.items():
        assert r['request'] == actual[k]['request']
        expected = '/ok-' in k or k.endswith('-changed')
        if r['accepted'] != expected or actual[k]['accepted'] != expected:
            print(k,r,actual[k])
    print(len(native), 'project checks')
