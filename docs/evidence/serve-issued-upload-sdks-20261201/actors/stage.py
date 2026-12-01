"""Handoff real release bytes between six installed SDKs through the registered engine and native TLS."""
from pathlib import Path
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid

here = Path(__file__).resolve().parent
repo = here.parents[1]
workspace = repo.parent
host = workspace.parents[1]
actors = workspace/'realtime-sdk-call-controls-src/tools/serve_audit'
sdk_stage = repo/'build/realtime-sdk-calls'
sys.path.insert(0,str(sdk_stage))
import issued_calls as setup
from tools.serve_realtime import transcription_acceptance as realtime
from tools.serve_recovery import journal
from tools.serve_service.package import read, require, save, sha
from urllib.parse import parse_qsl

CLIENTS=setup.CLIENTS
LIMITS=dict(starts=1,ingress_starts=1,sdk_requests=40,chats=1,controls=80,seconds=260)
RELEASE=repo/'docs/evidence/serve-live-outbound-sip-20261201'
SEED=workspace/'agent-history-sdk-src/build/live-call-sdk/issued-03/plan.json'

def prepare(out):
    setup.prepare(out,SEED,host,RELEASE,sdk_stage/'software-media-01')
    plan=read(out/'plan.json')
    plan.update(schema='q4t-issued-sdk-upload-handoff-v1',limits=LIMITS,upload_source=str(RELEASE/'delivery.json'),
                upload_source_sha256=sha(RELEASE/'delivery.json'),scope='Issued native TLS multipart handoff, private loopback')
    for name in (Path(__file__),here/'namespace.sh',actors/'upload_business.py',actors/'upload_business.mjs'):
        plan['sources'][str(name.resolve())]=sha(name)
    save(out/'plan.json',plan)

class Stage(realtime.Stage):
    limits=LIMITS

    def extra_model_args(self):
        return ['--object-store-dir',str(self.out/'objects')]

    def request(self, sdk_index, action, role, path, method, *, ident=None, body=None, status=200):
        self.budget('sdk_requests')
        sdk=CLIENTS[sdk_index]
        lang,version=sdk.split('-',1)
        loc=self.plan['sdks'][sdk]; ca=self.plan['tls']['certificate']
        cmd=[loc,'-I','-B',actors/'upload_business.py'] if lang=='python' else [self.plan['node'],actors/'upload_business.mjs',loc]
        req=dict(base=f"https://127.0.0.1:{self.plan['public_port']}/v1",key=self.keys[role],version=version,
                 action=action,ca=ca,id=ident,body=body or {})
        proc=subprocess.run(cmd,input=json.dumps(req),capture_output=True,text=True,timeout=18,
            env={**os.environ,'NO_PROXY':'*','NODE_EXTRA_CA_CERTS':ca})
        require(proc.returncode==0,sdk+' '+action+' '+proc.stderr.replace(self.keys[role],'[redacted]')[-450:])
        reply=json.loads(proc.stdout)
        row=reply['wire']; data=reply['data']
        self.wire.append(dict(sdk=reply['sdk'],action=action,role=role,wire=row,data=data))
        save(self.out/'wire.json',self.wire)
        require(reply['sdk']==sdk and (row['lang'],row['version'],row['method'],row['path'],row['status'])==
                ('python' if lang=='python' else 'js',version,method,'/v1'+path,status),
                'Attribution or route mismatch: '+str(row))
        require(sorted(parse_qsl(row['query'],strict_parsing=True))==([('limit','50'),('purpose','user_data')] if action=='list' else []),'Request query')
        require(all(re.fullmatch('[a-f0-9]{64}',row[k]) for k in ('request_sha256','reply_sha256'))
                and re.fullmatch('req-[a-f0-9]{32}',row['trace']) and row['trace'] not in self.traces,'Wire identity')
        self.traces.add(row['trace'])
        if status>=400:
            require(data['status']==status and bool(data['error']),'Missing typed SDK failure')
        return data

    def business(self):
        self.wire,self.traces=[],set()
        self.snapshot('before')
        path=Path(self.plan['upload_source']); content=path.read_bytes()
        h=hashlib.sha256(content).hexdigest(); md5=hashlib.md5(content,usedforsecurity=False).hexdigest()
        require(h==self.plan['upload_source_sha256']==sha(RELEASE/'delivery.json'),'Changed project delivery file')
        cut=len(content)//2
        files=[]; uploads=[]; parts=[]; cancelled=[]
        def create(sdk, role, filename):
            obj=self.request(sdk,'upload',role,'/uploads','POST',body=dict(filename=filename,bytes=len(content),mime_type='text/plain',purpose='user_data'))
            require(obj['status']=='pending' and obj['filename']==filename and obj['bytes']==len(content) and obj['id'] not in uploads,'Invalid upload')
            uploads.append(obj['id'])
            return obj['id']
        for i,(start,add,finish,readers) in enumerate(((2,0,1,(0,2)),(4,2,4,(4,)),(5,3,5,(5,)))):
            owner=('alpha','beta','alpha')[i]; foreign='beta' if owner=='alpha' else 'alpha'
            name=f'rev640-release-{i}.txt'; uid=create(start,owner,name)
            chunk_ids=[]
            for blob in (content[cut:],content[:cut]):
                row=self.request(add,'part',owner,f'/uploads/{uid}/parts','POST',ident=uid,body={'data':base64.b64encode(blob).decode()})
                require(row['object']=='upload.part' and row['upload_id']==uid and row['id'] not in parts,'Part identity')
                parts.append(row['id']);chunk_ids.append(row['id'])
            result=self.request(finish,'complete',owner,f'/uploads/{uid}/complete','POST',ident=uid,body=dict(part_ids=chunk_ids[::-1],md5=md5))
            f=result['file'];fid=f['id'];files.append(fid)
            require(result['id']==uid and result['status']=='completed' and f['filename']==name and f['bytes']==len(content),'Incomplete file')
            for sdk in readers:
                found=self.request(sdk,'list',owner,'/files','GET')
                require(found['ids']==[fid] and not found['has_more'],'Unexpected owner file list')
                meta=self.request(sdk,'retrieve',owner,'/files/'+fid,'GET',ident=fid)
                require(all(meta.get(k)==f[k] for k in ('id','filename','bytes','purpose','created_at')),'File metadata changed')
            self.request(finish,'retrieve',foreign,'/files/'+fid,'GET',ident=fid,status=404)
            received=self.request(start,'download',owner,'/files/'+fid+'/content','GET',ident=fid)
            require(received==dict(bytes=len(content),sha256=h),'Downloaded content differs from released record')
            deleted=self.request(finish,'delete',owner,'/files/'+fid,'DELETE',ident=fid)
            require(deleted['id']==fid and deleted['deleted'] is True,'Failed to delete derived file')
        for i in (0,1,2,3,4):
            own='beta' if i%2 else 'alpha'
            uid=create((2,4,5)[i%3],own,f'cancel-rev640-release-{i}.txt')
            if i==0:
                self.request(i,'cancel','beta',f'/uploads/{uid}/cancel','POST',ident=uid,status=404)
            row=self.request(i,'cancel',own,f'/uploads/{uid}/cancel','POST',ident=uid)
            require(row['id']==uid and row['status']=='cancelled','Pending upload not cancelled')
            cancelled.append(uid)
        require(len(self.wire)==40==len(self.traces) and len(set(files))==3 and len(uploads)==8,'Incomplete upload scenario')
        self.core('after-uploads')
        self.snapshot('drained')
        save(self.out/'business.json',dict(status='PASS',files=files,uploads=uploads,parts=parts,cancelled=cancelled,source_sha256=h,
             source_bytes=len(content),wire_sha256=sha(self.out/'wire.json'),chat=read(self.out/'after-uploads.wire')['choices'][0]['message']['content'].strip()))

def run(out):
    plan=read(out/'plan.json')
    pub,svc,_=setup.registered(host,RELEASE)
    require(plan['schema']=='q4t-issued-sdk-upload-handoff-v1' and pub['publication_revision']==plan['publication']==640 and
        pub['primary']==plan['manifest'] and str(svc/'engine/q4t')==plan['binary'] and pub['engine']==plan['binary_sha256'],'Release changed')
    require(os.readlink('/proc/self/ns/net')!=plan['host_netns'] and not subprocess.check_output(['ip','route','show','default']).strip()
            and [d['ifname'] for d in json.loads(subprocess.check_output(['ip','-j','addr']))]==['lo'],'Network isolation')
    os.environ.update(Q4T_SERVICE_ID=str(uuid.uuid4()),Q4T_POLICY_PARENT_PID=str(os.getpid()),
                      Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())),Q4T_MODEL_GENERATION='1')
    Stage(plan).run()

if __name__=='__main__':
    action, tag=sys.argv[1:]; assert re.fullmatch('stage-[0-9]{2}',tag)
    if action=='prepare':prepare(here/tag)
    else:
        assert action=='run'
        run(here/tag)
