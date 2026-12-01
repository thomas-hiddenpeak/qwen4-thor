"""Run six cross-version project record lifecycles on the actual registered native release."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

here = Path(__file__).resolve().parent
repo = here.parents[1]
workspace = repo.parent
host = workspace.parents[1]
branch = workspace / 'realtime-sdk-call-controls-src'
release = workspace / 'live-media-plugin-policy-src/docs/evidence/serve-live-media-discovery-20261201'
sdk_stage = repo / 'build/realtime-sdk-calls'
sys.path.insert(0, str(sdk_stage))
import issued_calls as setup
from tools import serve_audit
serve_audit.__path__ = [str(branch/'tools/serve_audit'), *serve_audit.__path__]
from tools.serve_audit import agent_registry_business, response_record_business
from tools.serve_audit.sdk_business_evidence import Catalog
from tools.serve_realtime.transcription_acceptance import Stage as Base
from tools.serve_recovery import journal
from tools.serve_service.package import read, require, save, sha

clients = setup.CLIENTS
limits = dict(starts=1, ingress_starts=1, sdk_requests=42, chats=1, controls=120, seconds=240)
seed = workspace/'agent-history-sdk-src/build/live-call-sdk/issued-03/plan.json'
modules = ('agent_registry_business.py', 'agent_registry_reader.py', 'agent_registry_reader.mjs',
           'response_record_business.py', 'project_review_business.py', 'sdk_business_evidence.py')


def prepare(out):
    setup.prepare(out, seed, host, release, sdk_stage/'software-media-01')
    plan = read(out/'plan.json')
    require(plan['publication'] == 642, 'New registered release expected')
    for path in (here/'stage.py', here/'namespace.sh', *(branch/'tools/serve_audit'/m for m in modules)):
        plan['sources'][str(path)] = sha(path)
    node = Path(plan['sdk_node'])
    require(node.is_absolute() and node.is_file(), 'Prepared stock Node interpreter is unavailable')
    plan['sources'][str(node)] = sha(node)
    plan.update(schema='q4t-issued-sdk-response-selectors-v1', limits=limits)
    save(out/'plan.json', plan)


class Stage(Base):
    limits = limits

    def extra_model_args(self):
        return ['--object-store-dir', str(self.out/'objects')]

    def business(self):
        publication = read(release/'delivery.json')['publication']
        require(publication['publication_revision'] == self.plan['publication'], 'Release changed')
        self.snapshot('before')
        catalog = Catalog.published()
        cfg = dict(base=f"https://127.0.0.1:{self.plan['public_port']}/v1",
                   certificate=self.plan['tls']['certificate'], owner=self.keys['alpha'], peer=self.keys['beta'],
                   family='public-method', capture_sdk_headers=True, timeout_seconds=25)
        all_rows = []
        cases = []
        with ExitStack() as stack:
            actors = {}
            for name in clients:
                output = stack.enter_context((self.out/(name+'.log')).open('x'))
                actors[name] = stack.enter_context(agent_registry_business.reader(
                    name, self.plan['sdks'][name], cfg, output, node=self.plan['sdk_node']))
            def exchange(name, command):
                self.budget('sdk_requests')
                packet = response_record_business.observe(actors[name], command)
                all_rows.append(dict(sdk=name, **packet))
                save(self.out/'wire.json', all_rows)
                return packet
            for index, name in enumerate(clients):
                result = response_record_business.case(name, clients[(index+1) % len(clients)],
                    publication, exchange, catalog, owner='owner' if index % 2 == 0 else 'peer')
                cases.append({k:v for k,v in result.items() if k != 'rows'})
                save(self.out/'cases.json', cases)
        require(len(all_rows) == 42 and len({row['wire']['trace'] for row in all_rows}) == 42
                and len({c['counted'] for c in cases}) == 1 and len({c['id'] for c in cases}) == 6,
                'Incomplete records, token counts differ across selectors, or traces repeated')
        self.core('after-responses')
        self.snapshot('drained')
        save(self.out/'business.json', dict(status='PASS', records=cases, chat='42',
             wire_sha256=sha(self.out/'wire.json'), source_sha256=sha(release/'delivery.json')))


def run(out):
    plan = read(out/'plan.json')
    pub, service, _ = setup.registered(host, release)
    require(plan['schema'] == 'q4t-issued-sdk-response-selectors-v1' and plan['publication'] == pub['publication_revision']
            and plan['manifest'] == pub['primary'] and plan['binary'] == str(service/'engine/q4t')
            and plan['delivery_sha256'] == sha(release/'delivery.json'), 'Registered service identity differs')
    require(os.readlink('/proc/self/ns/net') != plan['host_netns'] and not subprocess.check_output(
        ['ip','route','show','default']).strip() and [link['ifname'] for link in json.loads(
            subprocess.check_output(['ip','-j','addr']))] == ['lo'], 'Expected loopback-only private namespace')
    os.environ.update(Q4T_SERVICE_ID=str(uuid.uuid4()), Q4T_POLICY_PARENT_PID=str(os.getpid()),
        Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())), Q4T_MODEL_GENERATION='1')
    Stage(plan).run()


if __name__ == '__main__':
    action, tag = sys.argv[1:]
    assert re.fullmatch('stage-[0-9]{2}', tag)
    if action == 'prepare':
        prepare(here/tag)
    else:
        assert action == 'run'
        run(here/tag)
