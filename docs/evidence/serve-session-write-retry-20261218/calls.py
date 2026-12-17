"""Drop successful replies to two real SDK resource methods, inside the test process."""
import json
import hashlib
import openai
import httpx2 as httpx


def exercise(origin, key, agent, transport, observe):
    assert openai.__version__ == '3.55.1'
    reports = {}
    for kind, path, beta in [('session', '/v1/chatkit/sessions', 'chatkit_beta=v1'),
                             ('secret', '/v1/realtime/client_secrets', None)]:
        rows = []
        reports[kind] = dict(sdk='python-'+openai.__version__, attempts=rows)
        def intercept(req):
            n=len(rows)
            assert n<2 and str(req.url)==origin+path and req.method=='POST'
            assert req.headers.get_list('authorization')==['Bearer '+key]
            assert req.headers.get_list('x-stainless-retry-count')==[str(n)]
            assert req.headers.get_list('openai-beta')==([beta] if beta else [])
            digest=hashlib.sha256(req.content).hexdigest()
            if n:assert rows[0]['sha256']==digest
            res=transport(req)
            value=res.json()
            redacted=dict(value)
            if not n:
                assert res.status_code==200, (kind,res.status_code,value.get('error',{}).get('code'))
                if kind=='session':
                    assert redacted.pop('client_secret').startswith('cksec_')
                    assert value['id'].startswith('cksess_') and value['status']=='active'
                    assert value['workflow']['id']==agent
                    reports[kind]['session_id']=value['id']
                else:
                    assert redacted.pop('value').startswith('ek_')
                reports[kind]['issued']=True
            else:
                assert res.status_code==409 and value['error']['code']=='stored_write_outcome_unknown'
                assert res.headers.get_list('x-should-retry')==['false']
            rows.append(dict(sha256=digest,count=n,status=res.status_code))
            observe('lost-'+kind+'-'+str(n),req,res,beta,redacted)
            if not n:
                res.close()
                raise httpx.ReadError('discard initial successful response',request=req)
            return res
        with openai.OpenAI(api_key=key,base_url=origin+'/v1',max_retries=2,
                http_client=httpx.Client(transport=httpx.MockTransport(intercept),trust_env=False)) as client:
            try:
                if kind=='session':
                    client.beta.chatkit.sessions.create(user='retry-test',workflow={'id':agent})
                else:
                    client.realtime.client_secrets.create(session={'type':'realtime'})
                raise AssertionError('retry incorrectly accepted')
            except openai.APIStatusError as err:
                assert err.status_code==409 and err.code=='stored_write_outcome_unknown' and len(rows)==2
                reports[kind]['code']=err.code
    return reports
