"""Replay the six managed Chat replies with the actual reader and distribution schemas."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
from jsonschema import Draft202012Validator

def load(path):
    return json.loads(path.read_bytes())

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--records', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--engine', type=Path, help='sealed engine directory')
    parser.add_argument('--role', choices=('primary','fallback'))
    parser.add_argument('--source', type=Path, help='source checkout if the current directory is elsewhere')
    args = parser.parse_args()
    if not __debug__:
        raise ValueError('Run with assertions enabled')
    if args.engine and not args.role:
        parser.error('The engine identity must be bound to a role')
    src = args.source or Path(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True).strip())
    if args.engine:
        schemas = args.engine / 'declarations/schemas'
        public = load(schemas / 'openapi.json')
        transport = load(schemas / 'response.json')
        readers = args.engine / 'clients/tools/examples'
    else:
        public = load(src / 'docs/serve-openapi-bundle-v1.json')
        transport = load(src / 'docs/serve-transport-v1.schema.json')
        readers = src / 'tools/examples'
    receipt = load(args.records / 'managed.json')
    compressed = (args.records / 'managed.http.json.gz').read_bytes()
    assert sha(compressed) == receipt['wire_archive_sha256']
    wires = json.loads(gzip.decompress(compressed))
    sys.path.insert(0,str(readers))
    import chat_client
    assert Path(chat_client.__file__).resolve() == (readers/'chat_client.py').resolve()
    root_validator = Draft202012Validator(public)
    transport_validator = Draft202012Validator(transport)
    expected_js,inputs,frames = [],[],0
    roles=[args.role] if args.role else ['primary','fallback']
    for role in roles:
        record=receipt['roles'][role]
        if args.engine:
            assert sha((args.engine.parent/'manifest.json').read_bytes()) == record['manifest']
            with (args.engine/'q4t').open('rb') as program:
                assert hashlib.file_digest(program,'sha256').hexdigest() == record['program']
        for exchange in record['exchanges']:
            name=exchange['operation'];raw=wires[role][name].encode()
            assert sha(raw) == exchange['sha256'] and len(raw)==exchange['bytes']
            sse=exchange['mime']=='text/event-stream'
            if sse:
                data=[line[6:] for line in raw.splitlines() if line.startswith(b'data: ')]
                assert data.pop()==b'[DONE]'
                values=[json.loads(line) for line in data]
            else:
                values=[json.loads(raw)]
            schema=public['paths'][exchange['path']]['post']['responses']['200']['content'][exchange['mime']]['schema']
            route=root_validator.evolve(schema=schema)
            standalone=transport_validator.evolve(schema=transport['$defs']['chunk' if sse else 'completion'])
            for value in values:
                standalone.validate(value);route.validate(value)
            reader=chat_client.read_sse if sse else chat_client.read_json
            result=reader(io.BytesIO(raw))
            assert result.usage == record['usage'][name]
            if name=='request_tool':
                call,=result.message['tool_calls']
                assert call['id']==record['real_tool_id'] and call['function']['name']=='read_project_audio'
            elif name=='audio_answer':
                assert result.message['content']==record['audio_answer']=='交易'
                assert result.usage['q4t_audio_preparation']==dict(input_tokens=70,output_tokens=11,audio_tokens=55)
            elif name=='budget_answer':
                assert result.message['content']==record['budget_answer'] and result.message['content'].strip()=='710003'
                assert result.usage['q4t_thinking_budget']['limit']==result.usage['q4t_thinking_budget']['consumed']==0
            else:raise ValueError('Unknown operation')
            expected_js.append(result.usage);inputs.append(['sse' if sse else 'json',raw.decode()]);frames+=len(values)
    node="""import {readFileSync} from 'node:fs';import {pathToFileURL} from 'node:url';
const reader=await import(pathToFileURL(process.argv[1]));const inputs=JSON.parse(readFileSync(0,'utf8'));
console.log(JSON.stringify(inputs.map(([type,text])=>(type==='sse'?reader.parseSseWire:reader.parseJsonWire)(Buffer.from(text)).result.usage)));"""
    js=subprocess.check_output(['node','--input-type=module','-e',node,str(readers/'js/chat_client.mjs')],
                               input=json.dumps(inputs).encode(),timeout=25)
    assert json.loads(js)==expected_js and len(inputs)==3*len(roles)
    print(json.dumps(dict(roles=roles,requests=len(inputs),frames=frames,schemas=2,readers=2,model_starts=0)))
if __name__=='__main__':main()
