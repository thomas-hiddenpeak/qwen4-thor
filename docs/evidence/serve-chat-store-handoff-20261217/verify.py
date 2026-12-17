"""Verify handoff records and reject altered histories, mutations or copy boundaries."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ISSUED = HERE.parent/'serve-combined-delivery-20261217'
GUARD = HERE.parent/'serve-chat-history-guard-20261217'


def read(name, folder=HERE):
    data = (folder/name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def provenance():
    links = read('links.json.gz')
    assert set(links) == {'primary','fallback','current'}
    assert len({entry['binary'] for entry in links.values()}) == 3
    packages = read('registration/packages.json', ISSUED)
    assert read('issued.json', ISSUED)['publication']['publication_revision'] == 794
    for role, entry in links.items():
        assert entry['role'] == role
        assert entry['probe'] == sha256((HERE/'probe.cpp').read_bytes()).hexdigest()
        assert len(entry['linked']) == 14
        if role == 'current':
            original = read('unit.json.gz',GUARD)['candidate-link']
            assert entry['linked'] == original['linked']
            assert entry['engine'] == original['engine']
            assert entry['source_manifest'] == original['manifest']
            for name,digest in entry['headers'].items():
                assert sha256((HERE.parents[2]/'include/q4t/server'/name).read_bytes()).hexdigest()==digest
        else:
            original = read(role+'-linked.json', ISSUED)
            assert entry['linked'] == original['libraries']
            assert entry['engine'] == original['engine'] == packages[role]['binary']
            assert entry['source_manifest'] == packages[role]['shell']['source_manifest_sha256']
    return links


def check(links, stages):
    last, rows = {}, {}
    for stage, role, length, files in zip(stages, ('primary','current','fallback','current'),
                                          (4,11,10,13), (4,6,6,6), strict=True):
        assert stage['role'] == role and stage['binary'] == links[role]['binary']
        assert stage['exit'] == 0 and len(stage['calls']) == length
        assert stage['before'] == last and len(stage['after']) == files
        last = stage['after']
        for row in stage['calls']:
            rows[row['name']] = row
    assert list(rows) == (
        'old-save old-edit old-read old-page legacy-read legacy-page legacy-foreign legacy-lookup '
        'new-save new-read legacy-condition legacy-erase new-page new-edit new-read-after-edit '
        'rollback-legacy rollback-read rollback-page rollback-foreign rollback-condition '
        'rollback-edit-condition rollback-erase-condition rollback-intact rollback-edit rollback-current '
        'resumed-read resumed-page resumed-lookup resumed-latest foreign-erase resumed-erase replace '
        'replacement stale-lookup stale-erase replacement-intact replacement-page legacy-intact').split()
    prior, fresh = rows['new-read']['tag'], rows['replacement']['tag']
    assert prior != fresh and all(re.fullmatch('[0-9a-f]{32}',h) for h in (prior,fresh))
    misses = {'legacy-foreign','rollback-foreign','foreign-erase'}
    rejected = {'rollback-condition','rollback-edit-condition','rollback-erase-condition'}
    conflicts = {'legacy-condition','legacy-erase','stale-lookup','stale-erase'}
    conditions = rejected | conflicts | set(('new-page new-edit new-read-after-edit resumed-read '
        'resumed-page resumed-lookup resumed-latest foreign-erase resumed-erase').split())
    tagged = {'new-read','new-page','new-read-after-edit','resumed-read','resumed-page','resumed-latest'}
    replaced = {'replacement-intact','replacement-page'}
    wire = read('wire.json.gz',GUARD)
    oldid, cid = 'chatcmpl-legacy','chatcmpl-current'
    for name,row in rows.items():
        status, code = 200, ''
        if name in misses:
            status, code = 404, 'object_not_found'
        if name in rejected:
            status, code = 400, 'invalid_request'
        if name in conflicts:
            status, code = 409, 'stored_chat_history_changed'
        if name == 'legacy-lookup':
            status, code = 409, 'stored_write_outcome_unknown'
        assert (row['status'],row['error']) == (status,code), name
        assert row['tag'] == (prior if name in tagged else fresh if name in replaced|{'replacement'} else '')
        args = row['args']
        assert args['owner'] == ('client:b' if name in misses else 'client:a')
        target = oldid if name.startswith(('old-', 'legacy-')) or name=='rollback-legacy' else cid
        if name in ('old-save','new-save','replace'):
            key = 'create-b' if name == 'replace' else 'create-a'
            assert args['method'] == 'SAVE'
            assert args['prompt'] == dict(json.loads(wire[key+'.request']),request_id=target)
            expected = dict(json.loads(wire[key+'.wire']),id=target,created=rows['old-save']['body']['created'])
            assert args['completion'] == row['body'] == expected
            continue
        if name in ('legacy-erase', 'rollback-erase-condition','foreign-erase','resumed-erase','stale-erase'):
            method = 'DELETE'
        elif name.endswith('-lookup') or name in ('old-edit','new-edit','rollback-edit-condition','rollback-edit'):
            method = 'POST'
        else:
            method = 'GET'
        assert args['method']==method
        path = '/v1/chat/completions/'+target + ('/messages' if name.endswith('-page') else '')
        if name in conditions|replaced:
            path += '?q4t_history_id='+(fresh if name in replaced else prior)
        assert args['target'] == path, name
        if method == 'POST':
            if name in ('old-edit','legacy-lookup'):
                value,key = 'old','old-key'
            elif name in ('new-edit','resumed-lookup','stale-lookup'):
                value,key = 'first','fresh-key'
            else:
                value,key = ('rollback' if name=='rollback-edit' else 'must-not-apply'),''
            body = dict(metadata={'test':value})
            if 'lookup' in name:
                body['q4t_replay_only'] = True
            assert json.loads(args['body']) == body and args['key']==key
        if status != 200:
            assert row['body'] == (dict(param='query') if status==400 else None)
            continue
        if method == 'DELETE':
            assert row['body'] == dict(id=target,object='chat.completion.deleted',deleted=True)
            continue
        creation = 'old-save' if target==oldid else 'replace' if name.startswith('replacement') else 'new-save'
        if name.endswith('-page'):
            messages = rows[creation]['args']['prompt']['messages']
            ids = ['chatmsg_'+sha256(f'{target}:{i}'.encode()).hexdigest() for i in range(len(messages))]
            data = [dict(msg,name=None,content_parts=None,id=uid) for msg,uid in zip(messages,ids,strict=True)]
            assert row['body'] == dict(object='list',data=data,first_id=ids[0],last_id=ids[-1],has_more=False)
        else:
            expected = rows[creation]['body']
            if target==oldid:
                expected = dict(expected,metadata=dict(test='old'))
            elif name in ('rollback-current','rollback-edit','resumed-read','resumed-latest'):
                expected = dict(expected,metadata=dict(test='rollback'))
            elif creation=='new-save' and name!='new-read':
                expected = dict(expected,metadata=dict(test='first'))
            assert row['body']==expected, name


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without optimization')
    links, stages = provenance(), read('observations.json.gz')
    check(links,stages)
    for index, pos, field, value in [
        (2,None,'role','current'), (3,None,'before',{}), (3,None,'exit',1),
        (1,0,'tag','1'*32), (1,2,'status',200), (2,6,'status',200),
        (3,0,'tag',''), (3,2,'body',stages[3]['calls'][3]['body']),
        (3,3,'body',stages[3]['calls'][2]['body']), (3,7,'tag',stages[1]['calls'][5]['tag']),
        (3,9,'status',200), (3,11,'body',stages[1]['calls'][8]['body'])]:
        altered = deepcopy(stages)
        row = altered[index]
        if pos is not None:
            row = row['calls'][pos]
        row[field] = value
        try:
            check(links,altered)
        except AssertionError:
            continue
        raise AssertionError((index,pos,field))
    print('3 linked versions, 4 isolated stores, 38 operations, 12 counterexamples, no GPU')
