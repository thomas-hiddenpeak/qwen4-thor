"""Verify a recorded Skills lifecycle against its source ZIPs and object identities."""
import base64
import hashlib
from urllib.parse import parse_qsl

from .producer_sdk_evidence import require


def verify(sdk, actor, archives):
    rows = actor['requests']
    require(actor['sdk'] == sdk and len(rows) == 16, 'Unexpected Skills SDK or request count')
    mode = 'generic' if sdk == 'python-2.8.1' else 'resource'
    require(actor['mode'] == mode, 'Skills client interface differs')
    traces = [row['trace'] for row in rows]
    require(all(isinstance(trace, str) and trace.strip() for trace in traces)
            and len(set(traces)) == len(rows), 'Missing or duplicate request ID')

    def call(index, method, path, *, query=(), status=200, mime='application/json'):
        row = rows[index]
        require((row['method'], row['path'], row['status'], row['mime']) ==
                (method, path, status, mime), 'Skills route, status or content type differs')
        require(sorted(parse_qsl(row['query'], strict_parsing=True, keep_blank_values=True)) ==
                sorted(query), 'Skills query or cursor differs')
        if mime == 'application/json':
            return row['reply']
        return row

    def download(index, path, data):
        row = call(index, 'GET', path, mime='application/zip')
        require((row['bytes'], row['sha256']) == (len(data), hashlib.sha256(data).hexdigest()),
                'Skill ZIP differs from the uploaded archive')

    def missing(index, path):
        body = call(index, 'GET', path, status=404)
        require(set(body) == {'error'} and body['error']['code'] == 'object_not_found',
                'Expected a missing or foreign Skill')

    def page(body, resource, more):
        require(body['object'] == 'list' and body['data'] == [resource] and
                body['first_id'] == body['last_id'] == resource['id'] and body['has_more'] is more,
                'Skill page identity, contents or termination differs')

    collection = '/v1/skills'
    first = call(0, 'POST', collection)
    sid = first['id']
    require(sid == actor['skill'] and sid.startswith('skill_') and first['object'] == 'skill'
            and first['name'] == 'release-check'
            and first['description'] == 'Read the primary published project release.' and
            first['latest_version'] == first['default_version'] == '1', 'Unexpected created Skill')
    skill = collection + '/' + sid
    versions = skill + '/versions'
    require(call(1, 'GET', skill) == first, 'Read returned a different Skill')
    page(call(2, 'GET', collection, query=[('limit', '100')]), first, False)
    download(3, skill + '/content', archives['primary'])
    second = call(4, 'POST', versions)
    require(second['id'] == actor['version'] and second['id'].startswith('skillver_')
            and second['object'] == 'skill.version' and second['skill_id'] == sid
            and second['version'] == '2' and second['name'] == first['name']
            and second['description'] == 'Read the fallback published project release.',
            'Unexpected second version')
    params = [('order', 'asc'), ('limit', '1')]
    first_page = call(5, 'GET', versions, query=params)
    require(len(first_page['data']) == 1, 'First version is missing')
    initial = first_page['data'][0]
    require(initial['object'] == 'skill.version' and initial['skill_id'] == sid
            and initial['version'] == '1' and initial['id'].startswith('skillver_')
            and initial['id'] != second['id'] and initial['description'] == first['description'],
            'Version page belongs to a different Skill or revision')
    page(first_page, initial, True)
    page(call(6, 'GET', versions, query=[*params, ('after', initial['id'])]), second, False)
    require(call(7, 'GET', versions + '/2') == second, 'Version retrieval returned another revision')
    encoded = call(8, 'GET', versions + '/2/content')
    require(base64.b64decode(encoded, validate=True) == archives['fallback'],
            'JSON download differs from version two')
    missing(9, skill)
    changed = call(10, 'POST', skill)
    require(changed == dict(first, latest_version='2', default_version='2',
                            description=second['description']), 'Default Skill version was not updated')
    download(11, skill + '/content', archives['fallback'])
    deleted = call(12, 'DELETE', versions + '/1')
    require(deleted == dict(id=initial['id'], version='1', deleted=True, object='skill.version.deleted'),
            'Deleted version differs from the first version')
    missing(13, versions + '/1')
    require(call(14, 'DELETE', skill) == dict(id=sid, object='skill.deleted', deleted=True),
            'Deleted the wrong Skill')
    missing(15, skill)
    return rows
