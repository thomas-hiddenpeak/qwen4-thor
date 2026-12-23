"""Bind the issued history reads to the original model-produced session and its public SDK trace."""
from .agent_registry_sdk_evidence import finish, issued_run
from .producer_sdk_evidence import capture, require
from .session_history_business import METHODS, verify_matrix


def session_history_campaign(directory, clients, catalog):
    proof, actors = issued_run(directory, 'serve-hosted-skill-archives-20261130', clients)
    old = directory.parent / 'serve-agent-turn-cache-20261127/sdk-business.json'
    producer = capture(old, proof['producer_sha256'])
    cpu = capture(directory / 'cpu.json', proof['cpu_receipt_sha256'])
    witness = producer['observations']
    require(producer['stage'] == 'foreground_native_tls_and_stock_sdk_verified'
            and witness['model_starts'] == 1 and witness['fresh_chat'] == '42'
            and cpu['producer_sha256'] == proof['producer_sha256']
            and proof['source_objects_sha256'] == cpu['frozen_live_source']['retained_objects_sha256']
            and proof['runtime']['retained_history_files_unchanged'] == cpu['frozen_live_source']['retained_files']
            and proof['owner_session'] == witness['session'] and proof['child'] == witness['child']
            and proof['historical_answers'] == [witness['first_answer'], witness['followup_answer']],
            'Stored session, original model turns or retained object identity differs')
    measured = {sdk: actors[sdk] for sdk in clients}
    verify_matrix(measured, clients, witness, catalog)
    packets = []
    for sdk, actor in measured.items():
        rows = actor['requests']
        successes = {r['schema'] for r in rows if r['status'] == 200}
        denied = {r['schema'] for r in rows if r['status'] == 404 and r['role'] == 'peer'}
        require(successes == denied == set(METHODS) and
                proof['per_sdk'][sdk] == dict(accessor=actor['mode'], requests=len(rows),
                                              owner_success=14, peer_denied=8, wrong_parent_denied=2),
                'Public history methods, actor or ownership evidence differs')
        packets.extend((sdk, row) for row in rows)
    return finish(directory, 'agent-session-history', proof, actors, packets, {'200': 85, '404': 60})
