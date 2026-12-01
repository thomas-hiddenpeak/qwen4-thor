"""Seal a real voice run after checking its request bodies, SDK summaries, GPU samples and resource cleanup."""
import copy
import json
import os
from pathlib import Path
import sys

import stage
from voice_lifecycle_receipt import replay
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.serve_audit import voice_lifecycle_business as checks

require, read, save, sha = stage.require, stage.read, stage.save, stage.sha


def negative_controls(rows, clips, summaries):
    cases=[
        ('legacy control attributed as named','consent',lambda r:r.update(invocation='named')),
        ('consent upload from another fixture','consent',lambda r:r['request']['recording'].update(sha256=clips['sample']['sha256'])),
        ('other SDK version','register',lambda r:r.update(sdk_version='0.0.0')),
        ('owner attribution','foreign-consent',lambda r:r.update(role='alpha')),
        ('SDK speech differs from delivered bytes','speech',lambda r:r['sdk_result'].update(bytes=1)),
        ('missing recorded binary Accept','speech',lambda r:r.pop('request_accept')),
        ('other Accept media type','speech',lambda r:r.update(request_accept='audio/wav')),
        ('response ignored binary Accept','speech',lambda r:r.update(response_mime='audio/wav')),
        ('silent WAV','speech',lambda r:r['audio'].update(peak=0.0,rms=0.0)),
        ('independent transcript differs','asr',lambda r:r['reply'].update(text='A different sentence.')),
        ('revocation accepted another voice','revoked-speech',lambda r:r.update(status=200)),
        ('cleanup acknowledgement differs','delete-voice',lambda r:r['reply'].update(deleted=False)),
        ('request ID used twice','read',lambda r:r.update(trace=rows[0]['trace']))]
    rejected=[]
    for title,label,mutate in cases:
        data=copy.deepcopy(rows)
        mutate(next(row for row in data if row['label']==label))
        try:
            replay(data,clips,summaries)
        except (RuntimeError,ValueError):
            rejected.append(title)
        else:
            raise RuntimeError('Accepted modified evidence: '+title)
    return rejected


def verify_bytes(out, rows):
    for row in rows:
        folder=out/row['sdk']
        prefix=folder/row['label']
        request=Path(str(prefix)+'.wire.request')
        response=prefix.with_suffix('.wire')
        sdk=prefix.with_suffix('.sdk.json')
        require(sha(request)==row['request_sha256'] and request.stat().st_size==row['request_bytes']
                and sha(response)==row['response_sha256'] and response.stat().st_size==row['response_bytes']
                and sha(sdk)==row['sdk_receipt_sha256'] and read(prefix.with_suffix('.packet.json'))==row,
                'Private request/response bytes differ from wire record')
        summary=read(sdk)
        actual=summary['exchanges']
        require(len(actual)==1 and actual[0]['request_sha256']==row['request_sha256']
                and actual[0]['response_headers']['x-request-id']==row['trace']
                and actual[0]['accept']==row['request_accept']
                and actual[0]['response_headers']['content-type'].partition(';')[0]==row['response_mime']
                and actual[0]['sdk_version']==row['sdk_version'] and summary['invocation']==row['invocation']
                and summary.get('result')==row['sdk_result'], 'Stock SDK receipt differs')
        if row['label']=='speech':
            require(sha(folder/'speech.wav')==row['response_sha256'],'ASR input differs from the actual voice output')


def accept(tag):
    require(bool(stage.re.fullmatch(r'stage-[0-9]{2}',tag)),'Invalid run')
    out=stage.repo/'.q4t-work'/('issued-voice-sdk-'+tag)
    lease=out/'lease'
    outcome=read(lease/'exit.json')
    samples=[json.loads(line) for line in (lease/'nvml-queries.jsonl').read_text().splitlines()]
    verify_lease_samples(outcome,samples)
    identity=read(out/'model-identity.json')
    require(outcome['lease_inherited_by_child'] and outcome['status']=='COMPLETED' and samples
            and outcome['nvml_session']['worker_reaped']
            and {pid for sample in samples for pid in sample['pids']}=={identity['pid']},
            'The strict GPU observations did not cover the owned backend')
    pub,service,_,_,pins=stage.registered()
    plan=read(out/'plan.json')
    result,cleanup,business=(read(out/name) for name in ('result.json','cleanup.json','business.json'))
    require(result['status']==business['status']=='PASS' and plan['limits']==stage.limits
            and result['counts']['sdk_requests']==business['sdk_requests']==80
            and result['counts']['chats']==result['counts']['starts']==result['counts']['ingress_starts']==1
            and all(result['counts'][k]<=v for k,v in stage.limits.items() if k!='seconds')
            and result['seconds']<=stage.limits['seconds'], 'Execution budget or completion differs')
    require(result['default_unchanged'] and len(plan['protected'])==20
            and all(sha(p)==expected for p,expected in plan['protected'].items())
            and all(sha(p)==expected for p,expected in plan['sources'].items())
            and sha(stage.evidence/'delivery.json')==plan['delivery_sha256']
            and plan['binary_sha256']==result['binary_sha256']==pub['engine']
            and plan['publication']==business['publication']==pub['publication_revision']
            and plan['manifest']==business['manifest']==pub['primary']==pins['manifest'],
            'Source or registered deployment changed')
    require(not cleanup['remaining'] and cleanup['ports_released'] and cleanup['lease_continuously_held']
            and cleanup['model_exit']==0 and
            read(out/'after-voices.wire')['choices'][0]['message']['content'].strip()==business['chat']=='42',
            'Cleanup or independent Chat failed')
    clips={k:stage.capture.describe(Path(v['path'])) for k,v in plan['clips'].items()}
    rows=read(out/'wire.json')
    require(sha(out/'wire.json')==business['wire_sha256'] and read(out/'clients.json')==business['clients'],
            'Business summary or source wire differs')
    verify_bytes(out,rows)
    replay(rows,clips,business['clients'])
    negatives=negative_controls(rows,clips,business['clients'])
    directory=stage.stage/('accepted-'+tag)
    directory.mkdir(mode=0o700,exist_ok=False)
    for name in ('business.json','wire.json'):
        os.link(out/name,directory/name)
    checked=dict(status='PASS',revision=pub['publication_revision'],manifest=pub['primary'],engine=pub['engine'],
          ingress=plan['ingress_sha256'],publication_sha256=plan['delivery_sha256'],model_starts=1,ingress_starts=1,
          chats=1,chat='42',sdk_requests=80,wire_sha256=business['wire_sha256'],business_sha256=sha(out/'business.json'),
          source_commit=plan['prep_source'],fixture_plan_sha256=plan['fixture_plan_sha256'],clips=clips,
          actors={Path(p).name:sha(p) for p in (stage.stage/'stage.py',stage.stage/'namespace.sh',
             stage.stage/'capture_business.py',stage.stage/'voice_lifecycle_receipt.py',
             Path(stage.capture.__file__),Path(checks.__file__),stage.repo/'tools/native_tts/voice_sdk.py',
             stage.repo/'tools/native_tts/voice_sdk.mjs',stage.repo/'tools/serve_protocol/sdk.mjs')},
          lease_status=outcome['status'],lease_sha256=sha(lease/'exit.json'),nvml_samples=len(samples),
          sampler_reaped=outcome['nvml_session']['worker_reaped'],nvml_sha256=sha(lease/'nvml-queries.jsonl'),
          model_exit=cleanup['model_exit'],zero_owned_processes=True,ports_released=True,unchanged_files=len(plan['protected']),
          captured_wires=len(rows),actual_sdk_errors=26,positive_wires=54,negative_replays=negatives,
          elapsed_seconds=round(result['seconds'],3),external_route=False,
          cpu_sha256=plan['cpu_sha256'],private_sha256={n:sha(out/n) for n in (
             'plan.json','result.json','cleanup.json','counts.json','clients.json','after-voices.wire')})
    save(directory/'issued.json',checked)
    print('Accepted',len(rows),'actual private TLS exchanges from six SDKs and',len(samples),'GPU samples.',flush=True)


if __name__=='__main__':
    accept(sys.argv[1])
