"""Q01 preflight must examine the copy even if construction rereads the environment."""
import json
import os
from pathlib import Path
import sys
import openai
sys.path.insert(0,str(Path.cwd()))
from tools.examples.response_project_receipt import ResponsesReleaseLookup

results = {}
for mode in ('clean','count','key'):
    for beta in (False,True):
        for async_ in (False,True):
            os.environ.pop('OPENAI_CUSTOM_HEADERS',None)
            api = (openai.AsyncOpenAI if async_ else openai.OpenAI)(
                api_key='fixture',base_url='https://fixture.invalid/v1')
            job = object.__new__(ResponsesReleaseLookup)
            job.api, job._beta = api, beta
            if mode!='clean':
                os.environ['OPENAI_CUSTOM_HEADERS'] = ('Idempotency-Key: global' if mode=='key'
                                                       else 'X-Stainless-Retry-Count: 7')
            try:
                job._open({},True,asynchronous=async_).close()
                verdict = 'allowed'
            except ValueError as error:
                assert 'operation header' in str(error), error
                verdict = 'stopped'
            if async_:
                import asyncio
                asyncio.run(api.close())
            else:
                api.close()
            results[f'{mode}/{beta}/{async_}'] = verdict
print(json.dumps(dict(version=openai.__version__,results=results)))
