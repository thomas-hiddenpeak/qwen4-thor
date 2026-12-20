"""Generate transport cases from archived SDK replies and unmodified native service windows."""
import json
import gzip
from pathlib import Path
import runpy
import sys

ROOT = Path.cwd()/'docs/evidence'
previous = runpy.run_path(str(ROOT/'serve-compact-tools-20261220/cases.py'))


def cases(tag):
    for row in previous['cases'](tag):
        seal = row['window']['output'][-1]
        if seal['encrypted_content'] == 'fixture-only':
            # Structural marker only. No synthetic continuation goes to a service.
            seal['encrypted_content'] = 'q4tc1:'+seal['id']+':q4t1:fixture-only'
            if row['key'].endswith('/raw-no-status'):
                # The unframed historical negative is still invalid. With a projected
                # native window this is now a pending call, as seen in #976.
                yield {**row, 'window':dict(row['window'],output=[*row['window']['output'][:-1],
                       dict(seal,encrypted_content='fixture-only')])}
                row = dict(row,key=row['key']+'-projected',valid=True)
        yield row
    for prefix, name, after, beta in [
        ('','standard','standard_resume',False), ('','beta','beta_resume',True),
        ('owned-','read','resume',True), ('parent-','failed','failed_resume',False),
        ('parent-','cancelled','cancelled_resume',True)
    ]:
        path = ROOT/'serve-compact-retained-20261220'/(prefix+'https.json.gz')
        wire = json.loads(gzip.decompress(path.read_bytes()))['wire']
        yield dict(key=('beta' if beta else 'standard')+'/native-'+name,valid=True,
                   request=json.loads(wire[name+'.request']), query='beta=true' if beta else '',
                   window=json.loads(wire[name+'.wire']), resume=json.loads(wire[after+'.request']),
                   reply=json.loads(wire[after+'.wire']))


if __name__=='__main__':
    print(json.dumps(list(cases(sys.argv[1]))))
