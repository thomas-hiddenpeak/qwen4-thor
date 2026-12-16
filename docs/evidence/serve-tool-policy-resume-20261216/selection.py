"""Match the public web-search projection, retaining the old fixture as a negative control."""
from pathlib import Path
import json
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from matrix import choice_cases


def selection():
    rows=choice_cases.cases()
    web=[name for name in rows if name.startswith('web_search-')]
    assert len(web)==8
    for name in web:
        row=rows[name]
        resource=json.loads(row['wire'])
        choice=resource['tool_choice']
        assert choice==row['request']['tool_choice']=={'type':'web_search'}
        if row['valid']:
            rows['original-unprojected']=dict(row,valid=False)
            for label,mode,items in [('optional','auto',[choice]),('wide','required',[choice,dict(type='file_search')])]:
                rep=dict(type='allowed_tools',mode=mode,tools=items)
                rows['wrong-'+label]=dict(row,valid=False,wire=json.dumps(dict(resource,tool_choice=rep)))
        resource['tool_choice']=dict(type='allowed_tools',mode='required',tools=[choice])
        row['wire']=json.dumps(resource)
    return rows


if __name__=='__main__':
    import sdk
    config,target=sys.argv[1:]
    rows=selection()
    results=sdk.run(json.loads(Path(config).read_bytes()),rows)
    with Path(target).open('x') as writer:
        json.dump(results,writer,separators=(',',':'))
    print({k:(sum(r.values()),len(r)-sum(r.values())) for k,r in results.items()})
