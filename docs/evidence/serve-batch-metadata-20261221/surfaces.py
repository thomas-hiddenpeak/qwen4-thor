"""Directly validate the request and the resource at each documented route."""
import json
from pathlib import Path
import sys
from jsonschema import Draft202012Validator
sys.path.insert(0,str(Path(__file__).resolve().parent))
from vectors import cases, project


def results(root):
    folder = root/'docs'
    source = json.loads((folder/'serve-application-v1.schema.json').read_bytes())
    routes = {}
    for name in ('serve-openapi-v1','serve-openapi-bundle-v1'):
        spec = json.loads((folder/(name+'.json')).read_bytes())
        bundled = 'bundle' in name
        defs = dict(components=spec['components']) if bundled else {'$defs':source['$defs']}
        for label,path,method,definition in (
            ('request','','post','batch_create'), ('create','','post','batch_resource'),
            ('lookup','/{batch_id}','get','batch_resource'), ('cancel','/{batch_id}/cancel','post','batch_resource'),
            ('list','','get','batch_list')):
            for_request = label=='request'
            op = spec['paths']['/v1/batches'+path][method]
            data = op['requestBody'] if for_request else op['responses']['200']
            ref = data['content']['application/json']['schema']['$ref']
            base = ('#/components/schemas/serve-application-v1.schema.json/' if bundled
                    else 'serve-application-v1.schema.json#/')
            assert ref==base+'$defs/'+definition,ref
            target = ref if bundled else '#/'+ref.split('#/')[1]
            check = Draft202012Validator(dict(defs,**{'$ref':target}))
            observed = {}
            for key,(request,_) in cases().items():
                job,page = project(request)
                observed[key] = check.is_valid(request if for_request else page if label=='list' else job)
            routes[name+'/'+label] = observed
    return routes


if __name__=='__main__':
    routes = results(Path.cwd())
    print(json.dumps(routes))
