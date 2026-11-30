"""Verify sealed standalone Responses compaction and owner continuation on the issued package."""
from collections import Counter
import json
import re

from .agent_registry_business import GENERIC, MODEL, projection
from .producer_sdk_evidence import capture, require
from .project_review_business import answer_text, sdk_projection
from .render_sdk_matrix import CATALOG, sha


STANDARD = '/responses/compact'
BETA = STANDARD + '?beta=true'
RESPONSE = '/responses'


def actor_rows(actor, sdk, publication, catalog, contract=None):
    """Reconstruct each continuation from the actual retained messages and issued seal."""
    rows = actor['rows']
    require(actor['sdk'] == sdk and len(rows) == 4, 'Missing compact SDK exchanges')
    windows = []
    selected = actor['replayed']
    require(type(selected) is int and selected in (0, 1), 'Unknown continuation selection')
    expected_answer = str(publication['publication_revision'])
    for index, (route, status) in enumerate(((STANDARD, 200), (BETA, 200), (RESPONSE, 400), (RESPONSE, 200))):
        row = rows[index]
        value, fields = row['reply'], row['body']
        generic = index < 2 and (sdk == 'python-2.8.1' or index == 1 and sdk in GENERIC)
        require(row['schema'] == route and catalog.match(row, client=sdk) == ('POST', route) and
                (row['status'], row['role'], row['mime'], row['beta'], row['query']) ==
                (status, 'peer' if index == 2 else 'owner', 'application/json', None, route.partition('?')[2])
                and row['accessor'] == ('generic' if generic else 'resource') and fields['model'] == MODEL
                and row['sdk_projection'] == projection(sdk_projection(value if status == 200 else None))
                and re.fullmatch(r'req-[0-9a-f]{32}', row['trace']), 'Compact HTTP target, role or SDK view differs')
        if contract is not None:
            require(contract.check_sdk(row, value, client=sdk)[:2] == ('POST', route), 'Incorrect JSON operation')
        if index < 2:
            first, report, last = fields['input']
            users = [first, last]
            require(all(u['type'] == 'message' and u['role'] == 'user' and u['status'] == 'completed'
                        for u in users) and first['id'] != last['id'] and
                    report['role'] == 'assistant' and json.loads(report['content'].split('\n', 1)[1]) == publication
                    and report['content'].count(expected_answer) >= 1 and
                    all(expected_answer not in u['content'][0]['text'] for u in users) and
                    expected_answer not in fields['instructions'], 'Private release report or question differs')
            output = value['output']
            require(value['object'] == 'response.compaction' and isinstance(value['id'], str) and value['id']
                    and len(output) == 3 and [x for x in output if x.get('role') == 'user'] == users,
                    'Compaction changed retained user items or kept the report')
            seal, = (x for x in output if x['type'] == 'compaction')
            require(seal['encrypted_content'].startswith('q4tc1:' + seal['id'] + ':') and
                    value['usage']['output_tokens'] > 0 and value['usage']['input_tokens'] > 0 and
                    value['usage']['total_tokens'] == value['usage']['input_tokens'] + value['usage']['output_tokens'],
                    'Missing generated, sealed and metered compact memory')
            windows.append(value)
        else:
            replay = dict(model=MODEL, input=windows[selected]['output'], max_output_tokens=64,
                          temperature=0, reasoning={'effort': 'none'}, store=False)
            require(fields == replay, 'Continuation differs from the original issued window')
            if index == 2:
                error = value['error']
                require(error['code'] == 'invalid_encrypted_content' and
                        all(x['id'] not in json.dumps(error) for x in replay['input']),
                        'Foreign client opened the window or learned a retained identity')
            else:
                require(value['status'] == 'completed' and value['error'] is None and value['incomplete_details'] is None
                        and answer_text(value).strip() == actor['answer'] == expected_answer, 'Owner lost the publication revision')
    require(windows[0]['id'] != windows[1]['id'] and projection(windows[0]['output']) != projection(windows[1]['output']),
            'Standard and Beta receipts reused one window')
    return rows


def compact_campaign(evidence, clients, catalog):
    directory = evidence / 'serve-sdk-routes-20261126'
    receipt = directory / 'compact-six-sdk-20261130.json'
    proof = json.loads(receipt.read_bytes())
    delivery_dir = evidence / 'serve-hosted-skill-archives-20261130'
    delivery = capture(delivery_dir / 'delivery.json', proof['release_sha256'])
    capacity = capture(delivery_dir / 'capacity.json', delivery['evidence_sha256']['capacity.json'])
    publication = delivery['publication']
    require(publication['status'] == proof['status'] == 'PASS' and
            publication['publication_revision'] == proof['revision'] and publication['desired'] == 'STOPPED' and
            (publication['primary'], publication['engine'], capacity['ingress']) ==
            (proof['manifest'], proof['engine'], proof['ingress']) and
            proof['official_openapi_sha256'] == json.loads(CATALOG.read_bytes())['official_openapi_sha256']
            and proof['protected_files'] == 20, 'Compact publication differs')
    first, resumed = proof['runs']
    for part, result, guard, code, total in ((first, 'FAIL', 'COMMAND_FAILED', 1, 4),
                                            (resumed, 'PASS', 'COMPLETED', 0, 21)):
        run, lease = part['runtime'], part['lease']
        require(run['status'] == result and run['ports_free'] and run['model_exit'] == 0 and run['starts'] == 1
                and run['unchanged_default'] and len(part['request_ids']) == run['recorded_requests'] == total
                and (lease['status'], lease['backend'], lease['returncode'], lease['inherited'])
                == (guard, 'nvml', code, True) and lease['samples'] > 0, 'Compact device lease or cleanup differs')
    wire = directory / 'compact-six-sdk-wire-20261130.json'
    actors = capture(wire, proof['wire_sha256'])
    require(set(actors) == set(clients) | {'independent-chat'}, 'Unexpected compaction SDK set')
    packets = []
    for index, sdk in enumerate(clients):
        require(actors[sdk]['replayed'] == index % 2, 'Unexpected selected continuation')
        packets.extend((sdk, row) for row in actor_rows(actors[sdk], sdk, publication, catalog))
    chat = actors['independent-chat']
    row, = chat['requests']
    choice, = row['reply']['choices']
    require(chat['sdk'] == 'python-3.55.1' and catalog.match(row, client=chat['sdk']) == ('POST', '/chat/completions')
            and row['status'] == 200 and choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42',
            'Independent model control differs')
    packets.append((chat['sdk'], row))
    codes = {r['trace']: r['status'] for _, r in packets}
    first_ids = [r['trace'] for r in actors[clients[0]]['rows']]
    require(first_ids == first['request_ids'] == [r['trace'] for r in proof['first_run_review']['actual_requests']]
            and proof['first_run_review']['original_model_answer'] == str(publication['publication_revision'])
            and set(resumed['request_ids']) == set(codes).difference(first_ids), 'Incorrect resumed request attribution')
    require(codes == proof['server_status'] and len(codes) == 25
            and Counter(codes.values()) == {200: 19, 400: 6}, 'Compact request IDs or server dispositions differ')
    source = dict(revision=proof['revision'], proof_sha256=sha(receipt), requests_sha256=sha(wire),
                  requests=len(packets), method='signed compact windows and owner continuations on the issued package')
    return 'compact-issued', packets, Counter(str(code) for code in codes.values()), source
