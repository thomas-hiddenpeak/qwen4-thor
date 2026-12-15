"""Collect original native SSE journals and independently stored results when present."""
import gzip
import json
from pathlib import Path
import tarfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2] if HERE.parent.name=='evidence' else HERE.parents[1]
EVIDENCE=ROOT/'docs/evidence'
FILES={
 'file-hidden':'serve-file-search-business-20261112/hidden.wire',
 'file-included':'serve-file-search-business-20261112/included.wire',
 'moderation':'serve-moderation-business-20261110/combined.wire',
 'summary':'serve-responses-summary-business-20261109/business-02/tool.wire',
 'refusal':'serve-refusal-business-20261112/response-refusal.wire',
 'compaction':'serve-compaction-business-20261109/automatic.wire',
 'probability':'serve-responses-business-20261109/business-01/probabilities-replay.wire',
 'probability-stored':'serve-responses-business-20261109/business-01/probabilities-get.wire',
}
TARS={'mcp':'serve-mcp-business-20261116/business.tar.gz',
      'web':'serve-web-search-business-20261117/records.tar.gz',
      'discovery':'serve-tool-discovery-business-20261113/business.tar.gz'}
BLOBS={'python':'serve-program-python-20261212/execution-wire.json.gz',
       'shell':'serve-program-shell-runtime-20261212/initial-wire.json.gz',
       'audio':'serve-responses-audio-20261212/wire.json.gz'}


def raw():
    for name,path in FILES.items():
        yield name,(EVIDENCE/path).read_bytes().decode()
    for name,path in TARS.items():
        with tarfile.open(EVIDENCE/path) as tar:
            for member in sorted(tar.getnames()):
                if member.endswith('.wire') and member.startswith(('business-03/' if name=='web' else 'business-02/')):
                    yield name+'-'+Path(member).stem,tar.extractfile(member).read().decode(errors='replace')
    for name,path in BLOBS.items():
        body=json.loads(gzip.decompress((EVIDENCE/path).read_bytes()))
        for n,s in body.items():
            if isinstance(s,str):yield name+'-'+n,s


def cases():
    stored={}
    samples=[]
    for name,s in raw():
        if s.startswith('{'):
            try: r=json.loads(s)
            except ValueError: continue
            if r.get('object')=='response' and r.get('status') in ('completed','cancelled','failed','incomplete'):
                stored.setdefault(r['id'],[]).append((name,r))
        if not s.startswith('event: response.created'):continue
        events=[json.loads(line[6:]) for line in s.splitlines() if line.startswith('data: {')]
        if not events:continue
        samples.append((name,events,s))
    for name,events,wire in samples:
        rid=events[0]['response']['id']
        last=events[-1].get('response')
        if last and last['status'] in ('completed','incomplete','failed'):
            source,body=next(((k,r) for k,r in stored.get(rid,[]) if r==last),('terminal',last))
        else:
            source,body=next(((k,r) for k,r in stored.get(rid,[]) if r['status']=='cancelled'),('missing',None))
        yield name,events,source,body,wire


if __name__=='__main__':
    for name,events,source,body,wire in cases():
        different=[]
        if body:
            for event in events:
                if event['type']=='response.output_item.done':
                    item=event['item']
                    if item!=body['output'][event['output_index']]:different.append(item['type'])
        print(name,len(events),source,body and body['status'],events[0]['sequence_number'],','.join(different))
