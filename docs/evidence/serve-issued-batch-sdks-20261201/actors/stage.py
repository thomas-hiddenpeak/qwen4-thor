"""Run real project Batches across the six installed SDKs under the issued native TLS service."""
from contextlib import ExitStack
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import sys
import time
import uuid

here = Path(__file__).resolve().parent
repo = here.parents[1]
workspace = repo.parent
host = workspace.parents[1]
branch = workspace/'realtime-sdk-call-controls-src'
release = workspace/'live-media-plugin-policy-src/docs/evidence/serve-live-media-discovery-20261201'
harness = repo/'build/realtime-sdk-calls'
sys.path.insert(0,str(harness))
import issued_calls as setup
from tools import serve_audit
serve_audit.__path__ = [str(branch/'tools/serve_audit'), *serve_audit.__path__]
import batch_project_records as check
from tools.serve_audit import agent_registry_business as actors
from tools.serve_audit.sdk_business_evidence import Catalog
from tools.serve_realtime.transcription_acceptance import Stage as Base
from tools.serve_recovery import journal
from tools.serve_service.package import read, save, sha, require

limits = dict(starts=1, ingress_starts=1, sdk_requests=65, file_requests=20, chats=1, controls=160, seconds=260)
seed = workspace/'agent-history-sdk-src/build/live-call-sdk/issued-03/plan.json'
dependencies = ('agent_registry_business.py','agent_registry_reader.py','agent_registry_reader.mjs',
                'batch_cancel_receipt.py','project_review_business.py','sdk_business_evidence.py')
schema='q4t-issued-batch-project-handoff-v1'


def prepare(out):
    setup.prepare(out,seed,host,release,harness/'software-media-01')
    plan=read(out/'plan.json')
    require(plan['publication']==642,'Unexpected registered release')
    paths=[here/'stage.py',here/'namespace.sh',here/'batch_project_records.py',here/'cpu-01/observations.json',
           *(branch/'tools/serve_audit'/name for name in dependencies)]
    plan['sources'].update({str(p):sha(p) for p in paths})
    node = Path(plan['sdk_node'])
    require(node.is_absolute() and node.is_file(), 'Prepared stock Node interpreter is unavailable')
    plan['sources'][str(node)] = sha(node)
    plan.update(schema=schema,limits=limits,scope='Two tenants and six independent Batch clients on private native TLS')
    save(out/'plan.json',plan)


class Stage(Base):
    limits=limits

    def extra_model_args(self):
        return ['--object-store-dir',str(self.out/'objects')]

    def file_request(self, role, method, path, body=None, mime=None):
        self.budget('file_requests')
        key=self.keys['alpha' if role=='owner' else 'beta']
        conn=http.client.HTTPSConnection('127.0.0.1',self.plan['public_port'],timeout=15,context=self.tls)
        try:
            headers={'Authorization':'Bearer '+key}
            if mime is not None:
                headers['Content-Type']=mime
            conn.request(method,path,body,headers=headers)
            reply=conn.getresponse()
            data=reply.read(1024*1024+1)
            trace=reply.getheader('x-request-id')
            require(reply.status==200 and len(data)<=1024*1024 and check.TRACE.fullmatch(trace)
                    and trace not in self.traces,'File fixture did not finish its scoped request')
            self.traces.add(trace)
            self.file_rows.append(dict(role=role,method=method,path=path,status=reply.status,trace=trace,
                                       bytes=len(data),sha256=hashlib.sha256(data).hexdigest()))
            save(self.out/'file-wire.json',self.file_rows)
            return data
        finally:
            conn.close()

    def business(self):
        publication=read(release/'delivery.json')['publication']
        require(publication['publication_revision']==self.plan['publication'],'Release changed')
        self.snapshot('before')
        self.tls=ssl.create_default_context(cafile=self.plan['tls']['certificate'])
        self.traces=set()
        self.file_rows=[]
        files={role:{} for role in check.ROLES}
        input_bytes={}
        for role in check.ROLES:
            for kind in ('query','withdrawal'):
                raw=check.source_file(publication,role,kind)
                boundary='q4t-'+secrets.token_hex(16)
                head=('--'+boundary+'\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nbatch\r\n'
                      '--'+boundary+'\r\nContent-Disposition: form-data; name="file"; filename="'+role+'-'+kind+'.jsonl"\r\n'
                      'Content-Type: application/jsonl\r\n\r\n').encode()
                form=head+raw+('\r\n--'+boundary+'--\r\n').encode()
                meta=json.loads(self.file_request(role,'POST','/v1/files',form,'multipart/form-data; boundary='+boundary))
                require(check.FILE.fullmatch(meta['id']) and meta['bytes']==len(raw) and meta['purpose']=='batch',
                        'Uploaded project input file differs')
                files[role][kind]=meta['id']
                input_bytes[meta['id']]=dict(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
        cfg=dict(base='https://127.0.0.1:'+str(self.plan['public_port'])+'/v1',
                 certificate=self.plan['tls']['certificate'],owner=self.keys['alpha'],peer=self.keys['beta'],
                 family='public-method',capture_sdk_headers=True,capture_http_errors=True,timeout_seconds=30)
        wire=[]
        with ExitStack() as stack:
            sessions={}
            for client in setup.CLIENTS:
                log=stack.enter_context((self.out/(client+'.log')).open('x'))
                sessions[client]=stack.enter_context(actors.reader(client,self.plan['sdks'][client],cfg,log,node=self.plan['sdk_node']))
            def exchange(client, command):
                time.sleep(.07)
                self.budget('sdk_requests')
                row=check.observe(sessions[client],command)
                require(row['wire']['trace'] not in self.traces,'Repeated client trace')
                self.traces.add(row['wire']['trace'])
                wire.append(dict(sdk=client,**row))
                save(self.out/'wire.json',wire)
                return row
            summary=check.scenario(setup.CLIENTS,publication,files,exchange,Catalog.published(),lambda:time.sleep(1.3))
        removals={file:role for role,items in files.items() for file in items.values()}
        outputs={}
        for job in summary['jobs']:
            record=summary['terminal'][job['id']]
            role=job['role']
            for key in ('output_file_id','error_file_id'):
                if record.get(key):
                    require(check.FILE.fullmatch(record[key]) and record[key] not in removals,'Duplicate Batch result file')
                    removals[record[key]]=role
            if job['kind']=='query':
                path='/v1/files/'+record['output_file_id']+'/content'
                raw=self.file_request(role,'GET',path)
                check.verify_output(raw,role,publication)
                outputs[role]=dict(file=record['output_file_id'],sha256=hashlib.sha256(raw).hexdigest(),
                                   text=raw.decode('utf-8'))
        require(set(outputs)==set(check.ROLES),'Expected real model outputs for both tenants')
        for file,role in removals.items():
            ack=json.loads(self.file_request(role,'DELETE','/v1/files/'+file))
            require(ack['id']==file and ack['deleted'] is True,'Owned Batch result not removed')
        self.core('after-batches')
        self.snapshot('drained')
        save(self.out/'business.json',dict(status='PASS',publication=self.plan['publication'],files=files,
             source_sha256=sha(release/'delivery.json'),input_bytes=input_bytes,handoff=summary,
             outputs=outputs,retired=list(removals),chat='42',wire_sha256=sha(self.out/'wire.json'),
             file_wire_sha256=sha(self.out/'file-wire.json')))


def run(out):
    plan=read(out/'plan.json')
    pub,service,_=setup.registered(host,release)
    require(plan['schema']==schema and plan['publication']==pub['publication_revision'] and
            plan['manifest']==pub['primary'] and plan['binary']==str(service/'engine/q4t') and
            plan['delivery_sha256']==sha(release/'delivery.json'),'Issued Batch identity differs')
    links=json.loads(subprocess.check_output(['ip','-j','addr']))
    require(os.readlink('/proc/self/ns/net')!=plan['host_netns'] and [link['ifname'] for link in links]==['lo']
            and not subprocess.check_output(['ip','route','show','default']).strip(),'Private loopback required')
    os.environ.update(Q4T_SERVICE_ID=str(uuid.uuid4()),Q4T_POLICY_PARENT_PID=str(os.getpid()),
                      Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())),Q4T_MODEL_GENERATION='1')
    Stage(plan).run()


if __name__=='__main__':
    action,tag=sys.argv[1:]
    assert re.fullmatch('stage-[0-9]{2}',tag)
    if action=='prepare':
        prepare(here/tag)
    else:
        assert action=='run'
        run(here/tag)
