"""Offline verification of the installed pair and the operator handoff at issuance."""
from datetime import datetime
import gzip
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EVIDENCE = HERE.parents[1]
OLD = EVIDENCE / 'serve-combined-delivery-20261217'
ENGINE = EVIDENCE / 'serve-tool-delivery-20261223'
TASKS = EVIDENCE / 'serve-tool-summary-continuity-20261223'
SUMMARY = EVIDENCE / 'serve-signed-summary-20261223'
SERVICE = EVIDENCE / 'serve-signed-service-20261224'
SDK = EVIDENCE / 'serve-paired-readers-20261223'
ROLES = ('primary', 'fallback')
sys.path.insert(0, str(ROOT))
from tools.ci.release_conditions import match
from tools.evalscope.nvml_process_query import verify_lease_samples


def read(p):
    return json.loads(p.read_bytes())


def pin(p):
    return sha256(p.read_bytes()).hexdigest()


def packages(record):
    old = read(OLD / 'issued.json')
    assert record['previous'] == old['publication']
    assert record['previous']['publication_revision'] == 794
    current = record['publication']
    assert record['status'] == current['status'] == 'PASS'
    assert current['publication_revision'] == 796
    txn = read(HERE / 'stopped-transaction.json')
    assert txn['publication'] == current == read(HERE / 'publication.json')
    assert txn['previous'] == record['previous']
    assert txn['evidence_manifest_sha256'] == record['verified_materials']
    assert txn['inputs'] == record['material_count'] == 631
    assert txn['binding_sha256'] == record['binding_sha256']
    assert txn['managed_business_sha256'] == record['qualification']['managed_sha256']
    assert txn['lease_sha256'] == record['monitored_registration']['lease_sha256']
    assert txn['strict_samples'] == record['monitored_registration']['samples']
    assert current['version_revision'] == record['previous']['version_revision'] + 1
    assert current['previous_profile_revision'] == record['previous']['profile_revision']
    assert current['profile_budget_preserved'] and current['desired'] == 'STOPPED'
    assert current['protected_files'] == 13 and current['model_starts'] == 0
    pair = read(HERE / 'packages.json')
    assert pair == read(TASKS / 'packages.json') and set(pair) == set(ROLES)
    binding = read(HERE / 'binding.json')
    assert pin(HERE / 'binding.json') == record['binding_sha256']
    assert binding['previous_revision'] == 794 and binding['model_starts'] == 0
    assert binding['distinct_services_and_engines']
    assert current['engine'] == pair['primary']['binary']
    assert len({p['binary'] for p in pair.values()} | {old['publication']['engine']}) == 3
    selection = read(HERE / 'installed-selection.json')
    assert pin(HERE / 'installed-selection.json') == record['qualification']['installed_selection']
    assert selection['selected'] == 'primary' and not selection['automatic_start']
    assert all(selection[k] is True for k in ('stable', 'durable', 'stopped', 'checked', 'selection_enabled',
                                             'release_ready'))
    assert all(selection[k] == current[k + '_revision'] for k in ('publication', 'version', 'profile'))
    assert set(selection['roles']) == set(ROLES)
    prior_pair = read(OLD / 'registration/packages.json')
    for role in ROLES:
        assert selection['roles'][role] == dict(
            manifest=current[role], binary=pair[role]['binary'], protocol=pair[role]['protocol'],
            parent_manifest=record['previous'][role], parent_binary=prior_pair[role]['binary'])
    programs = read(ENGINE / 'programs.json')
    assert programs['primary']['source'] != programs['fallback']['source']
    assert programs['primary']['ingress'] == programs['fallback']['ingress']
    for role in ROLES:
        source, package = programs[role], pair[role]
        assert source['source'] == package['native_source'] != record['runtime_source']
        assert source['engine'] == package['binary'] and source['ingress'] == package['ingress_sha256']
        assert source['protocol'] == package['protocol'] and source['parent_manifest'] == package['parent']
        assert source['parent_engine'] == prior_pair[role]['binary']
    distribution = read(HERE / 'distribution-plan.json')
    assert distribution == read(TASKS / 'distribution-plan.json')
    assert pin(HERE / 'distribution-plan.json') == record['distribution']['plan_sha256']
    readers = read(SDK / 'readers.json')
    for role in ROLES:
        seal = pair[role]
        assert current[role] == binding[role] == seal['manifest_sha256']
        assert seal['parent'] == old['publication'][role] != current[role]
        assert len(seal['client_files']) == 18
        assert readers['roles'][role]['files'] == seal['client_files']
        files = distribution['roles'][role]
        assert len(files['files']) == record['distribution']['members_per_role'] == 208
        assert len(files['changes']) == record['distribution']['changed_per_role'] == 24
        assert seal['client_source'] == distribution['client_commit'] == record['distribution']['client_commit']
        assert seal['manager'] == distribution['source_commit'] == record['distribution']['source']
    verified = match(read(HERE / 'queue-before.json'), old, HERE, issued=record, root=ROOT)
    assert verified == dict(read(HERE / 'condition-match.json'), issued_revision=796)
    assert verified['file_handoff']['status'] == 'verified'
    assert len(verified['groups']) == 37 and len(verified['source_receipts']) == 65
    issues = [issue for group in verified['groups'] for issue in group.get('source_cases', {})]
    assert len(issues) == len(set(issues)) == 36
    assert record['required_methods'] == 231 and record['declared_methods'] == 219
    assert record['exact_success_declarations'] == 217 and len(record['pending_methods']) == 12
    assert record['previous_private_profile']['physical_hard_limit_qualified'] is False


def phase(record):
    rows = read(HERE / 'reviews.json')
    assert [r['number'] for r in rows] == list(range(1480, 1485))
    for r in rows:
        assert r['branch'] == 'main' and r['conclusion'] == 'SUCCESS'
        assert r['review'] == 'COMMENTED' and r['reviewed'] == r['head']
        assert datetime.fromisoformat(r['reviewed_at']) <= datetime.fromisoformat(r['merged_at'])
    assert rows[-1]['merge'] == '61d2b5269770bb278772a17fe65ff09f6f08c9dd'
    compared = read(HERE / 'phase-source-comparison.json')
    assert record['runtime_source'] == compared['engine'] == rows[0]['merge']
    assert record['manager_review']['mergeCommit']['oid'] == compared['manager'] == rows[1]['merge']
    assert record['distribution']['source'] == compared['manager'] == record['day']['source']
    assert record['distribution']['client_commit'] == compared['client_source']
    assert compared['distribution_sha256'] == pin(HERE / 'distribution-plan.json')
    assert compared['source_paths'] == 188
    pair = read(HERE / 'packages.json')
    for role in ROLES:
        assert compared['roles'][role] == dict(files=208, manifest=record['publication'][role],
                                               binary=pair[role]['binary'])
    ci = record['delivery_timing']['ci']
    stage = record['source_phase']
    assert stage['checked'] and stage['commit'] == ci['headSha'] == rows[2]['merge'] == compared['phase']
    assert ci['conclusion'] == 'success' and ci['status'] == 'completed'
    assert stage['run'] == ci['url'] and stage['run'].endswith('/51365498900')
    suite = record['phase_host_suite']
    assert suite['total'] == suite['passed'] == 4617 and suite['skipped'] == suite['failed'] == 0
    with tarfile.open(SERVICE / 'sources.tar.gz', 'r:gz') as archive:
        for src in ('phase-source-comparison.json', 'source-reuse.json', 'conditions.json'):
            assert (HERE / src).read_bytes() == archive.extractfile(src).read()
        assert read(HERE / 'queue-before.json') == json.load(archive.extractfile('active-conditions.json'))
        assert suite == json.load(archive.extractfile('observed-host-suite.json'))
        assert stage == json.load(archive.extractfile('phase.json'))
        assert read(HERE / 'binding.json') == json.load(archive.extractfile('proof.json'))
        audit = json.load(archive.extractfile('success-audit.json'))
        assert record['keyed_receipts'] == audit['extra'] and audit['rejected'] == 20
    proofs = record['qualification']['source_validation']
    assert proofs == {p.name: pin(p / 'change-validation.json') for p in (ENGINE, TASKS, SUMMARY, SERVICE)}
    for folder in (ENGINE, TASKS, SUMMARY, SERVICE):
        receipt = read(folder / 'change-validation.json')
        assert receipt['level'] == 2
        assert all(pin(ROOT / p) == value for p, value in receipt['artifacts'].items())


def business(record):
    qualification = record['qualification']
    for name, key in [('packages.json', 'packages_sha256'), ('managed.json', 'managed_sha256'),
                      ('operator-readback.json', 'operator_readback'), ('installed-resource.json', 'resource_readback'),
                      ('installed-task-transitions.json', 'installed_transitions'), ('reviews.json', 'review_sha256'),
                      ('project-stream-sdks.json', 'sdk_matrix'), ('managed.http.tar.gz', 'recorded_streams')]:
        assert pin(HERE / name) == qualification[key]
    assert pin(ENGINE / 'device.json') == qualification['capacity_sha256']
    capacity = read(ENGINE / 'device.json')
    assert capacity['starts'] == qualification['capacity_starts'] == 4
    assert capacity['public_requests'] == qualification['capacity_http_requests'] == 52
    assert capacity['model_requests'] == qualification['capacity_generations'] == 14
    tasks = read(HERE / 'installed-task-transitions.json')
    assert tasks == read(TASKS / 'preflight.json')
    sparse = read(HERE / 'installed-task-transitions-sparse.json')
    assert sparse['needs_review'] == 6 and len(sparse['transitions']) == 6
    assert sparse == dict(tasks, transitions=sparse['transitions'], needs_review=6)
    for failed, passed in zip(sparse['transitions'], tasks['transitions']):
        assert failed['source'] == passed['source'] and failed['target'] == passed['target']
        assert failed['status'] == 'needs_review' and failed['reason'] == 'missing_archive'
        assert passed['status'] == 'reviewed' and passed['archive_sha256'] == pin(ROOT / passed['evidence'])
    assert tasks['needs_review'] == 0 and len(tasks['transitions']) == 6
    assert tasks['manifests']['candidate'] == {r: record['publication'][r] for r in ROLES}
    assert tasks['manifests']['previous'] == {r: record['previous'][r] for r in ROLES}
    task = record['project_task_review']
    assert task['lease'] == pin(TASKS / 'lease.json') and task['preflight_sha256'] == pin(TASKS / 'preflight.json')
    assert task['verification'] == pin(TASKS / 'change-validation.json')
    assert task['need_review'] == task['repeated_reads'] == 0
    assert task['reads'] == task['transitions'] == 6 and task['chat_requests'] == 12
    managed = read(HERE / 'managed.json')
    assert managed['status'] == 'PASS' and managed['physical_revision'] == 794
    assert managed['protected_files'] == 20 and managed['monitor_reaped']
    assert managed['lease_held_for_both'] and managed['answer_matches'] == 2
    assert managed['model_starts'] == qualification['managed_starts'] == 2
    assert managed['model_requests'] == qualification['managed_generations'] == 4
    assert managed['http_requests'] == qualification['managed_http_requests'] == 8
    with tarfile.open(SERVICE / 'managed.tar.gz') as source, tarfile.open(HERE / 'managed.http.tar.gz') as samples:
        assert managed == json.load(source.extractfile('result.json'))
        assert len(samples.getmembers()) == 4
        for item in managed['packages']:
            role = item['role']
            prefix = role + '/client/'
            assert item['package'] == record['publication'][role]
            assert source.extractfile(prefix + 'sdk.json').read() == samples.extractfile(prefix + 'sdk.json').read()
            raw = samples.extractfile(prefix + 'http.json.gz').read()
            assert sha256(raw).hexdigest() == item['metrics']['wire_sha256']
    spec = importlib.util.spec_from_file_location('matrix', OLD / 'registration/project_stream_matrix.py')
    matrix = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(matrix)
    matrix.HERE = HERE
    matrix.check(read(HERE / 'project-stream-sdks.json'))


def retention(record):
    plans = record['retention_plans']
    maintenance = record['maintenance']
    retired = read(HERE / 'retired.json')
    assert plans['physical_revision'] == 794 and not plans['files_moved']
    assert maintenance['status'] == 'PASS' and maintenance['unchanged'] and maintenance['model_starts'] == 0
    assert set(retired) == set(plans['reused']) == set(maintenance['pools']) == {'versions', 'generations', 'intents'}
    for name, field in [('versions', 'cycles'), ('generations', 'generations'), ('intents', 'requests')]:
        item = maintenance['pools'][name]
        plan = plans['reused'][name]
        done = retired[name]
        assert done['status'] == 'RETIRED' and done['deleted_files'] == 0 and not done['model_actions']
        assert item['unchanged_bytes_and_inodes']
        assert item['sha256'] == plan['plan_sha256'] == done['plan_sha256']
        assert item['archived'] == [plan['selected']] == done[field]
    lease = read(HERE / 'lease.json')
    rows = [json.loads(x) for x in gzip.decompress((HERE / 'registration-samples.jsonl.gz').read_bytes()).splitlines()]
    verify_lease_samples(lease, rows)
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['nvml_session']['worker_reaped'] and lease['compute_backend'] == 'nvml'
    assert lease['lease_inherited_by_child'] and rows and all(row['pids'] == [] for row in rows)
    witness = record['monitored_registration']
    assert witness['samples'] == len(rows) and witness['model_starts'] == 0
    assert witness['lease_sha256'] == pin(HERE / 'lease.json')
    duration = record['delivery_timing']['registration']
    steps = read(HERE / 'registration-intervals.json')
    start, end = (datetime.fromisoformat(duration[k]) for k in ('start', 'end'))
    assert abs((end - start).total_seconds() - duration['seconds']) < 1
    times = [start] + [datetime.fromisoformat(step['at']) for step in steps] + [end]
    assert times == sorted(times)
    assert steps[-1]['sha256'] == pin(HERE / 'publication.json')
    hashes = read(HERE / 'installed-selection.json')['source_hashes']
    seen = {Path(row['path']).name: row['sha256'] for row in steps}
    for name, value in hashes.items():
        assert len(value) == 64
        if name != 'registered.json':
            assert seen[name] == value
    assert [step['path'] for step in steps] == [
        'maintenance/generations-apply.stdout', 'maintenance/versions-apply.stdout',
        'maintenance/intents-apply.stdout', 'maintenance/result.json', 'publication/plan.json',
        'publication/publish.bound.stdout', 'publication/version-prepare.bound.stdout',
        'publication/version-register.bound.stdout', 'publication/status.bound.stdout',
        'publication/check.bound.stdout', 'publication/publish-status.bound.stdout',
        'publication/version-status.bound.stdout', 'publication/result.json']


def operator(record):
    day = record['day']
    assert day['day_owned_by'] == 'user' and day['model_starts'] == day['hours_executed'] == 0
    assert day['business_requests'] == 7250 and day['first_hour_business'] == 304 and day['audio_pairs'] == 25
    assert day['checked'] and day['source_verified'] and day['disk_preflight']['ready']
    assert day['source'] == day['product_source_commit'] == record['distribution']['source']
    assert day['native_source_commit'] == record['runtime_source']
    assert day['minimum_evidence_free_bytes'] == day['disk_preflight']['required_free_bytes'] == 12 * 2**30
    assert day['disk_preflight']['observed_free_bytes'] >= day['minimum_evidence_free_bytes']
    assert day['plan_sha256'] == '826cf068e5f17d5bc4e456af7f9f4574d2082a7e51673f4ea724aeab21ae3a9f'
    check = read(HERE / 'operator-readback.json')
    assert check['publication_revision'] == 796 and check['operator_sha256'] == day['operator_sha256']
    assert check['storage_ready'] and check['available_bytes'] >= check['minimum_bytes'] == 12 * 2**30
    assert check['result']['source_verified'] and check['result']['model_actions'] == 0
    assert check['result']['package']['manifest_sha256'] == record['publication']['primary']
    cold = record['cold']
    assert cold['checked'] and cold['model_actions'] == 0
    assert cold['source'] == cold['product_source_commit'] == day['source']
    assert cold['limits'] == dict(starts=1, chats=3, probes=1, controls=2000, seconds=600)
    assert not cold['host_units_modified'] and not cold['host_filter_installed'] and not cold['actually_executed']
    prepared = read(HERE / 'installed-resource.json')
    assert prepared['probe_sha256'] == pin(HERE / 'installed_resource_probe.py')
    assert prepared['protected_files'] == 13 and prepared['model_actions'] == 0
    assert prepared['empty_domain_removed'] and prepared['unchanged_run_directory']
    assert prepared['issued']['prepared'] and set(prepared['issued']['roles']) == set(ROLES)
    for role, config in prepared['issued']['roles'].items():
        assert config['manifest'] == record['publication'][role] and config['aware'] and config['version'] == 6
        assert len(config['launch_config_sha256']) == 64


def pressure():
    # Production replies and resource observations come from the same lease.
    with tarfile.open(SERVICE / 'pressure-01.tar.gz') as archive:
        for index, role in enumerate(ROLES):
            for offset in (0, 2):
                base = f'{index + offset}-{role}/'
                execution = json.load(archive.extractfile(base + 'execution.json'))
                assert execution['role'] == role
                raw = archive.extractfile(base + 'wire.json.gz').read()
                assert execution['wire_sha256'] == sha256(raw).hexdigest()
                data = json.loads(gzip.decompress(raw))
                cases = data['cases']
                for item in cases.values():
                    assert item['model_pid'] == execution['pid'] and item['status'] == 'PASS'
                    assert item['no_kernel_pressure'] and item['answers']['online'] == '42'
                if offset:
                    page = cases['page']
                    codes = {row['name']: row['status'] for row in page['requests']}
                    assert page['ingestion_attempts'] == 1 and codes['collection-ipc'] == 503
                    for name in ('collection', 'members', 'batch'):
                        assert codes[name + '-refused'] == 503
                        assert codes[name + '-small'] == codes[name + '-recovered'] == 200
                    continue
                for key, denied in [('files', {'refused'}),
                                    ('search', {'content-refused', 'search-refused', 'rewrite-refused'})]:
                    codes = {r['name']: r['status'] for r in cases[key]['requests']}
                    assert {k for k, status in codes.items() if status == 503} == denied
                    assert codes['foreign'] == 404
                    assert codes['online'] == 200
                    if key == 'files':
                        assert codes['first'] == codes['later'] == codes['recovered'] == 200
                    else:
                        assert codes['content-recovered'] == codes['search-recovered'] == 200
                ingest = cases['ingest']
                claim = ingest['waiting_claim']
                assert claim['state'] == 'running' and claim['attempts'] == 1 and len(claim['token_sha256']) == 64
                assert ingest['final_claim'] == dict(claim, state='terminal')
                obs = {item['label']: item for item in ingest['observations']}
                assert obs['limited']['headroom'] > ingest['cold_admission'] > obs['waiting']['headroom']
                for key in ('waiting', 'guarded', 'online'):
                    row = obs[key]
                    assert row['ingestion']['memory_waiting'] == row['ingestion']['owned'] == 1
                    assert row['ingestion']['memory_deferrals'] >= 1 and not row['ingestion']['active']
                    assert row['embedding']['state'] == 'metadata_ready' and row['embedding']['load_attempts'] == 1
                # This lease already served Files. No charge is a zero delta, not a zero counter.
                for field in ('prompt', 'generated'):
                    assert obs['saved'][field] == obs['guarded'][field] < obs['online'][field]
                assert obs['online']['generated'] == obs['complete']['generated']
                assert obs['complete']['prompt'] > obs['online']['prompt']
                assert obs['complete']['embedding']['state'] == 'ready'
                assert not obs['complete']['ingestion']['owned'] and not obs['complete']['ingestion']['memory_waiting']
    contracts = ('vector_jobs_memory_wait_keeps_claim_and_releases_client_lane',
                 'vector_jobs_memory_wait_observes_cancellation_and_original_expiry',
                 'vector_jobs_pressure_during_encoding_precedes_token_reservation',
                 'vector_jobs_pressure_after_quota_releases_before_invocation',
                 'vector_ingestion_cancel_after_committed_model_keeps_usage_without_publication')
    logs = (HERE / 'vector-host.log').read_text().splitlines()
    assert sorted(line.split('[PASS] ')[1] for line in logs) == sorted(contracts)


def coverage():
    data = read(HERE / 'coverage.json')
    assert data['commit'] == '61d2b5269770bb278772a17fe65ff09f6f08c9dd'
    assert data['base'] == read(OLD / 'issued.json')['runtime_source']
    assert data['receipts'] == 454 and data['level_two'] == 95 and not data['changed_artifacts']
    assert data['groups'] == 37 and data['sources'] == 65
    counts = data['source_inputs']
    fields = ('unchanged_receipt', 'reference_only', 'without_level_reference')
    assert [len(counts[k]) for k in fields] == [195, 153, 8]
    assert len(set().union(*(set(counts[k]) for k in fields))) == 356
    sets = ('prior_release', 'source_examples', 'candidate_evidence', 'final_supplements')
    assert [len(data[k]) for k in sets] == [3, 22, 6, 3]
    files = [name for k in sets for name in data[k]]
    assert len(set(files)) == len(files) == len(data['issuers'])
    for name in files:
        assert pin(ROOT / name) == data['issuers'][name]['sha256']
        assert read(ROOT / name)['level'] == 2
    scopes = data['unit_scope']
    assert pin(EVIDENCE / 'serve-stream-write-package-20261222/units.txt') == scopes['tests_log']
    assert read(ROOT / scopes['diagnostic'])['level'] == 1
    assert scopes['source'] in data['source_inputs']['without_level_reference']
    readers = read(HERE / 'client-channels.json')
    for key, counts in [('chat_responses_client_handoff', (7, 0)), ('tool_followup_client_handoff', (9, 3)),
                        ('project_title_client_handoff', (15, 5))]:
        row = readers[key]
        archive = read((ROOT / 'docs' / row['reader']).parent / 'readback.json')
        assert archive['final_archive_sha256'] == row['archive']
        code = {k: v for k, v in archive['files'].items() if k != 'LICENSE'}
        assert (len(code), len(row['separate_files'])) == counts
        assert row['code_files'] == len(code)
        for role in read(HERE / 'packages.json').values():
            assert [k for k, v in code.items() if role['client_files'].get(k) != v] == row['separate_files']


def main():
    if not __debug__:
        raise RuntimeError('Assertions must be enabled')
    record = read(HERE.parent / 'issued.json')
    assert record['stage'] == 'stopped_default_and_operator_handoff'
    packages(record)
    phase(record)
    business(record)
    retention(record)
    operator(record)
    pressure()
    coverage()
    print('Verified stopped rev796, registered pair, six task directions, 37 conditions, 160 SDK cases, '
          'strict lease, inert launch configurations and operator checks. No soak or cold start.')


if __name__ == '__main__':
    main()
