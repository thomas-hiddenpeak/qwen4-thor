"""Compare nested numeric enum equality with the existing native probe."""
from decimal import Decimal
from pathlib import Path
import json
import runpy
import sys
import subprocess

HERE = Path(__file__).resolve().parent
cases = runpy.run_path(str(HERE/'cases.py'))


def rows():
    x, y = '0.25000000000000001', '0.250000000000000010'
    z = '0.25000000000000002'
    for name, wrapper in [('array', lambda val: [val]), ('object', lambda val: dict(a=[val], b=1))]:
        for suffix, left, right, strict in [('duplicate', x, y, False), ('adjacent', x, z, True),
                                             ('types', 'true', '1', True), ('zero', '0', '-0.0', False),
                                             ('exponent', '250000000000000010e-18', x, False)]:
            row = next(c for c in cases['plans']() if c['name'] == 'choices:conversation:ordinary')
            row['name'] = name + '-' + suffix
            tool = cases['prior']['child'](row['resolved'][-2]['tools'])
            members = [wrapper('first'), wrapper('second')]
            if name == 'object':
                members[-1] = dict(reversed(list(members[-1].items())))
            tool['parameters']['properties']['score'] = dict(enum=members)
            yield json.dumps(row).replace('"first"', left).replace('"second"', right), strict



    for key in ('definitions', '$defs'):
        row = next(c for c in cases['plans']() if c['name'] == 'choices:conversation:ordinary')
        row['name'] = key
        tool = cases['prior']['child'](row['resolved'][-2]['tools'])
        ref = {'$ref': '#/' + key + '/bound'}
        tool['parameters'] = dict(type='object', properties=dict(score=ref),
                                  **{key: dict(bound=dict(type='number', minimum='precise'))})
        yield cases['wire'](row), key == '$defs'


def measurements(binary):
    from tools.serve_responses import stream_client as reader
    obs = {}
    for line, valid in rows():
        row = json.loads(line, parse_float=Decimal)
        proc = subprocess.run([binary], input=(line+'\n').encode(), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=5)
        name = row['name']
        if valid:
            assert proc.returncode == 0, proc.stderr
            result = json.loads(proc.stdout)
            assert result['name'] == name and cases['prior']['child'](result['active'])['strict'] is True
            native = 'strict'
        else:
            native = proc.stderr.decode().strip()
            assert proc.returncode == 3 and native.endswith('keyword outside the supported schema dialect'
                if name == 'definitions' else 'duplicate mathematical enum value'), (name, native)
        if name in ('definitions', '$defs'):
            obs[name] = dict(native=native)
            continue
        tool = cases['prior']['child'](row['resolved'][-2]['tools'])
        binding = reader._argument_binding(tool, 'resp_a')
        obs[name] = dict(native=native, inferred_strict=binding.strict)
    return obs


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
    print(json.dumps(measurements(sys.argv[2]), indent=2))
