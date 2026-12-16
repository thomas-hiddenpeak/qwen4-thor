"""Exercise profile migration decisions with fresh, explicitly synthetic fixture signatures."""
import copy
import json
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
ROOT=next(p for p in HERE.parents if (p/'.git').exists())
sys.path.insert(0,str(ROOT))
from tools.serve_recovery import profile_migration as migration
from tools.serve_recovery.test_profile_migration import MigrationTests, bind_records
BASE=ROOT/'docs/evidence/serve-program-inline-files-20261216/capabilities.json'
CURRENT=json.loads(BASE.read_bytes())['program']
NEW_FIELDS=('inline_file_output','max_vm_output_bytes','program_state_versions','new_program_state_version')
OLD={k:v for k,v in CURRENT.items() if k not in NEW_FIELDS}

def cases():
    yield 'old-auto',OLD,OLD,True,True
    yield 'new-auto',CURRENT,CURRENT,True,True
    yield 'explicit-up',OLD,CURRENT,False,True
    yield 'automatic-up',OLD,CURRENT,True,False
    yield 'explicit-down',CURRENT,OLD,False,False
    yield 'automatic-down',CURRENT,OLD,True,False
    for key in NEW_FIELDS:
        yield 'missing-'+key,OLD,{k:v for k,v in CURRENT.items() if k!=key},False,False
    for key,values in (
        ('program_state_versions',([2],[1],[2,1],[1,1,2],[1,2,3],[True,2],[1,2.0],None)),
        ('new_program_state_version',(1,True,2.0,'2',3)),
        ('max_vm_output_bytes',(0,1048577,1048576.0)),
        ('inline_file_output',('url',None)),
        ('direct_network_or_filesystem',(True,0)),
        ('shared_media_budget',(False,1)),('shared_output_budget',(False,1)),
        ('shared_native_call_budget',(False,1)),('output_media',('unknown',))):
        for value in values:
            for automatic in (False,True):
                label=f'{key}={value!r}-{"auto" if automatic else "explicit"}'
                yield label,CURRENT if automatic else OLD,dict(CURRENT,**{key:value}),automatic,False
    for key,value in (('shared_output_budget',1),('max_vm_output_bytes',1048576.0)):
        wrong=dict(CURRENT, **{key:value})
        yield 'matching-invalid-'+key,wrong,wrong,True,False
    for auto in [True,False]:
        extra=dict(CURRENT,other_modes=[{'num':1}])
        yield 'nested-'+str(auto),extra,dict(extra,other_modes=[{'num':True}]),auto,False

def run():
    fixture=MigrationTests()
    try:
        fixture.setUp()
        records,_=fixture.program_extension()
        def prepare(target,program):
            reg=copy.deepcopy(target)
            profile=copy.deepcopy(records)
            for record in profile.values():
                record['capabilities']['responses']['programmatic_tools']=copy.deepcopy(program)
            return reg,bind_records(reg,profile)
        result=[]
        for label,old,new,auto,expected in cases():
            a,ae=prepare(fixture.old,old)
            b,be=prepare(fixture.new,new)
            try:
                grant=migration.permit(a,b,ae,be,fixture.config,fixture.config,
                    allow_capability_extension=not auto,automatic=auto)
            except ValueError as err:
                passed=False
                reason=str(err)
            else:
                passed=True
                reason=grant['format']
            result.append(dict(case=label,automatic=auto,expected=expected,allowed=passed,reason=reason))
        return result
    finally:fixture.doCleanups()

if __name__=='__main__':
    print(json.dumps(run(),indent=2))
