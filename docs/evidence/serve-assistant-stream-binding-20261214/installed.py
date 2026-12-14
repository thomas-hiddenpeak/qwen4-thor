"""Compare the same raw frames against both registered client trees and current source."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from hashlib import sha256

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import ROOT, original, events, matrix

JS = """
import {pathToFileURL} from 'node:url';
import {readFileSync} from 'node:fs';
const {readAssistantMessages} = await import(pathToFileURL(process.argv[1]));
const data = JSON.parse(readFileSync(0, 'utf8'));
const rows = {};
for (const [name, row] of Object.entries(data)) {
  const {thread_id: threadId, run_id: runId, assistant_id: assistantId, tool_outputs: toolOutputs} = row.options;
  try {
    rows[name] = (await readAssistantMessages(row.events, {threadId, runId, assistantId, toolOutputs})).length;
  } catch (e) {
    if (!e.message.includes('Assistant')) throw e;
    rows[name] = 'rejected';
  }
}
console.log(JSON.stringify(rows));
"""


def readback(base, node, bound):
    prefix='tools/serve_responses/stream_client.'
    cases = matrix(original.CLIENTS[0])
    data = {k:dict(events=list(events(v['sse'])),options=v['options'] if bound else {})
            for k,v in cases.items() if v.get('reject')}
    spec=importlib.util.spec_from_file_location('reader',base/(prefix+'py'))
    reader=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    results={}
    for key,row in data.items():
        try:
            results[key]=len(reader.read_assistant_messages(row['events'],**row['options']))
        except ValueError as exc:
            assert 'Assistant' in str(exc)
            results[key]='rejected'
    js=json.loads(subprocess.check_output([node,'--input-type=module','-e',JS,base/(prefix+'mjs')],
                                         input=json.dumps(data).encode(),timeout=20))
    assert js==results
    hashes={prefix+suffix:sha256((base/(prefix+suffix)).read_bytes()).hexdigest()
            for suffix in ('mjs','py','d.mts')}
    return dict(hashes=hashes,python=results,node=js)


if __name__=='__main__':
    registration=HERE.parent/'serve-inference-contract-release-20261214/registration/packages.json'
    issued=json.loads(registration.read_bytes())
    rows={}
    for role in ('primary','fallback'):
        package=Path(issued[role]['package'])
        assert sha256((package/'manifest.json').read_bytes()).hexdigest()==issued[role]['manifest_sha256']
        result=readback(package/'engine/clients',sys.argv[1],False)
        assert all(issued[role]['client_files'][k]==v for k,v in result['hashes'].items())
        rows[role]=result
    rows['source']=readback(ROOT,sys.argv[1],True)
    print(json.dumps(rows,indent=2))
