"""Exercise the published Skills methods on an authenticated loopback TLS endpoint."""
import base64
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import ssl
import sys
from urllib.parse import urlsplit

import openai


def run(config):
    base = urlsplit(config['base'])
    assert base.scheme == 'https' and base.hostname == '127.0.0.1'
    assert openai.__version__ == config['version']
    archives = [Path(p).read_bytes() for p in config['archives']]
    assert [hashlib.sha256(v).hexdigest() for v in archives] == config['digests']
    wires = []

    def observe(response):
        url = response.request.url
        assert (url.scheme, url.host, url.port) == (base.scheme, base.hostname, base.port)
        data = response.read()
        mime = response.headers['content-type'].split(';')[0]
        row = dict(method=response.request.method, path=url.path, query=url.query.decode('ascii'),
                   status=response.status_code, trace=response.headers['x-request-id'], mime=mime)
        if mime == 'application/json':
            row['reply'] = json.loads(data)
        else:
            assert mime == 'application/zip'
            row.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        wires.append(row)

    def missing(call):
        try:
            call()
        except openai.NotFoundError as error:
            assert error.status_code == 404 and wires[-1]['reply']['error']['code'] == 'object_not_found'
        else:
            raise AssertionError('Expected missing or foreign skill')

    def bounded(request):
        assert len(wires) < 16 and request.url.host == base.hostname and request.url.port == base.port

    with ExitStack() as stack:
        def client(key):
            transport = openai.DefaultHttpxClient(
                verify=ssl.create_default_context(cafile=config['certificate']), trust_env=False,
                event_hooks={'request': [bounded], 'response': [observe]})
            return stack.enter_context(openai.OpenAI(base_url=config['base'], api_key=key,
                http_client=transport, max_retries=0, timeout=30, _strict_response_validation=True))

        api, peer = client(config['key']), client(config['peer'])
        generic = config['version'] == '2.8.1'
        assert hasattr(api, 'skills') != generic
        def upload(index):
            return ('records.zip', archives[index], 'application/zip')

        if generic:
            def add(path, index):
                return api.post(path, cast_to=dict, files={'files': upload(index)},
                                options={'headers': {'Content-Type': 'multipart/form-data'}})
            first = add('/skills', 0)
            sid = first['id']
            skill = '/skills/' + sid
            versions = skill + '/versions'
            assert api.get(skill, cast_to=dict) == first
            assert any(row['id'] == sid for row in api.get('/skills', cast_to=dict,
                       options={'params': {'limit':100}})['data'])
            assert api.get(skill+'/content', cast_to=bytes, options={'headers': {'Accept':'application/zip'}}) == archives[0]
            second = add(versions, 1)
            params = {'order':'asc', 'limit':1}
            page = api.get(versions, cast_to=dict, options={'params':params})
            following = api.get(versions, cast_to=dict, options={'params':dict(params,after=page['last_id'])})
            assert page['has_more'] is True and page['data'][0]['version'] == '1'
            assert following['has_more'] is False and following['data'] == [second]
            assert api.get(versions+'/2', cast_to=dict) == second
            encoded = api.get(versions+'/2/content', cast_to=bytes, options={'headers':{'Accept':'application/json'}})
            assert base64.b64decode(json.loads(encoded), validate=True) == archives[1]
            missing(lambda: peer.get(skill, cast_to=dict))
            changed = api.post(skill, cast_to=dict, body={'default_version':'2'})
            assert api.get(skill+'/content', cast_to=bytes, options={'headers':{'Accept':'application/zip'}}) == archives[1]
            removed = api.delete(versions+'/1', cast_to=dict)
            missing(lambda: api.get(versions+'/1', cast_to=dict))
            deleted = api.delete(skill, cast_to=dict)
            missing(lambda: api.get(skill, cast_to=dict))
        else:
            skills = api.skills
            first = skills.create(files=[upload(0)]).model_dump(exclude_unset=True)
            sid = first['id']
            assert skills.retrieve(sid).model_dump(exclude_unset=True) == first
            assert any(r.id == sid for r in skills.list(limit=100).data)
            assert skills.content.retrieve(sid).read() == archives[0]
            second = skills.versions.create(sid, files=[upload(1)]).model_dump(exclude_unset=True)
            page = skills.versions.list(sid, order='asc', limit=1)
            assert page.has_next_page() and [r.version for r in page.data] == ['1']
            following = page.get_next_page()
            assert not following.has_next_page() and [r.id for r in following.data] == [second['id']]
            assert skills.versions.retrieve('2', skill_id=sid).model_dump(exclude_unset=True) == second
            content = skills.versions.content.retrieve('2', skill_id=sid, extra_headers={'Accept':'application/json'})
            assert base64.b64decode(json.loads(content.read()), validate=True) == archives[1]
            missing(lambda: peer.skills.retrieve(sid))
            changed = skills.update(sid, default_version='2').model_dump(exclude_unset=True)
            assert skills.content.retrieve(sid).read() == archives[1]
            removed = skills.versions.delete('1', skill_id=sid).model_dump(exclude_unset=True)
            missing(lambda: skills.versions.retrieve('1', skill_id=sid))
            deleted = skills.delete(sid).model_dump(exclude_unset=True)
            missing(lambda: skills.retrieve(sid))
    assert first['object'] == 'skill' and first['default_version'] == first['latest_version'] == '1'
    assert second['object'] == 'skill.version' and second['skill_id'] == sid and second['version'] == '2'
    assert changed['id'] == sid and changed['default_version'] == changed['latest_version'] == '2'
    assert removed['deleted'] is True and removed['version'] == '1'
    assert deleted == {'id':sid, 'object':'skill.deleted', 'deleted':True}
    assert len(wires) == len({row['trace'] for row in wires}) == 16
    return dict(sdk='python-'+config['version'], mode='generic' if generic else 'resource',
                skill=sid, version=second['id'], requests=wires)


if __name__ == '__main__':
    print(json.dumps(run(json.load(sys.stdin))))
