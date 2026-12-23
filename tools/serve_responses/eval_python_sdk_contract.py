"""Replay the four native Evals HTTP envelopes through an installed Python SDK."""
import argparse
import hashlib
import json
from pathlib import Path

import openai

try:
    import httpx2 as httpx
except ImportError:
    import httpx


def parse_response(client, route, resource):
    if route == '/evals':
        return client.evals.create(data_source_config={'type': 'logs'},
                                   testing_criteria=[])
    if route == '/evals/{eval_id}/runs':
        return client.evals.runs.create(resource['eval_id'],
                                        data_source=resource['data_source'])
    if route == '/evals/{eval_id}/runs/{run_id}':
        return client.evals.runs.retrieve(resource['id'], eval_id=resource['eval_id'])
    if route != '/evals/{eval_id}/runs/{run_id}/output_items':
        raise ValueError(f'Unexpected captured route {route}')
    rows = resource['data']
    page = client.evals.runs.output_items.list(rows[0]['run_id'], eval_id=rows[0]['eval_id'])
    for modeled, raw in zip(page.data, rows, strict=True):
        assert modeled.id == raw['id'] and modeled.status == raw['status']
        assert [v.score for v in modeled.results] == [v['score'] for v in raw['results']]
    return page


def replay_targets(observed):
    # Anchor every derived request to the IDs issued by the two create calls.
    collection = '/evals/{eval_id}/runs'
    detail = collection + '/{run_id}'
    routes = [('/evals', 'post', 201), (collection, 'post', 201),
              (detail, 'get', 200), (detail + '/output_items', 'get', 200)]
    if [(r['path'], r['method'], r['status']) for r in observed] != routes:
        raise ValueError('Expected the four ordered Evals HTTP envelopes')
    eid = observed[0]['value']['id']
    run = observed[1]['value']
    rid = run['id']
    terminal = observed[2]['value']
    rows = observed[3]['value']['data']
    if (not eid.startswith('eval_') or not rid.startswith('evalrun_') or
            run['eval_id'] != eid or (terminal['eval_id'], terminal['id']) != (eid, rid)
            or len(rows) != 2 or len({r['id'] for r in rows}) != 2
            or any((r['eval_id'], r['run_id']) != (eid, rid) for r in rows)):
        raise ValueError('Captured evaluation, run or output rows disagree')
    return ['/v1' + path.format(eval_id=eid, run_id=rid) for path, _, _ in routes]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    parser.add_argument('--strict', action='store_true',
                        help='Enable the private SDK response-validation option.')
    args = parser.parse_args()
    raw = args.capture.read_bytes()
    observed = json.loads(raw)['wire']
    results = []
    for envelope, target in zip(observed, replay_targets(observed), strict=True):
        resource = envelope['value']

        requests = []

        def reply(request):
            actual = (request.method, request.url.raw_path)
            expected = (envelope['method'].upper(), target.encode())
            if requests or actual != expected:
                raise ValueError(f'Unexpected replay request {actual}, expected {expected}')
            requests.append(target)
            return httpx.Response(envelope['status'], json=resource)

        with httpx.Client(transport=httpx.MockTransport(reply), trust_env=False) as transport:
            options = {'_strict_response_validation': True} if args.strict else {}
            client = openai.OpenAI(api_key='offline', base_url='http://offline.invalid/v1',
                                   max_retries=0, http_client=transport, **options)
            row = {'path': envelope['path'], 'status': envelope['status']}
            try:
                parsed = parse_response(client, envelope['path'], resource)
                if 'id' in resource:
                    assert parsed.id == resource['id']
                row['parsed'] = type(parsed).__name__
            except openai.APIResponseValidationError as exc:
                row['issues'] = [{'field': issue['loc'], 'type': issue['type']}
                                 for issue in exc.__cause__.errors()]
            if requests != [target]:
                raise ValueError('SDK did not send the captured request')
            row['request_target'] = target
            results.append(row)
    print(json.dumps(dict(version=openai.__version__, strict=args.strict, cases=results,
                          capture_sha256=hashlib.sha256(raw).hexdigest())))
    return int(any('issues' in row for row in results))


if __name__ == '__main__':
    raise SystemExit(main())
