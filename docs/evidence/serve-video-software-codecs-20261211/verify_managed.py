"""Check the Responses wire from each installed-service entry point."""
from pathlib import Path
import gzip
import hashlib
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from verify_device import check_case, require


def verify(record, binary):
    require(hashlib.sha256(binary).hexdigest()==record['capture_sha256'],'capture identity')
    cases=json.loads(gzip.decompress(binary))
    require(set(cases)=={'primary','fallback'},'service packages')
    traces=[]
    for role, case in cases.items():
        job=record['packages'][role]
        traces.extend(check_case(case,record['clips']))
        require(job['metrics']['status']=='PASS' and job['metrics']['model_requests']==2 and
                job['metrics']['http_requests']==6 and job['cleanup']['normal_stop'] and
                job['cleanup']['owned_processes_gone'] and job['cleanup']['ports_free'], 'service lifecycle')
        require(job['observed']['business_ready'] and len(job['cleanup']['models'])==1 and
                job['observed']['engine_sha256']==job['binary'], 'actual managed model')
    require(len(traces)==len(set(traces))==12,'request traces')
    require(record['model_starts']==2 and record['model_requests']==4 and record['http_requests']==12,'request totals')


if __name__=='__main__':
    root=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent
    verify(json.loads((root/'managed.json').read_bytes()),(root/'managed.http.json.gz').read_bytes())
    print('Verified the sealed primary and fallback video service responses and cleanup.')
