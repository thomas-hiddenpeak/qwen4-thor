"""Use the shipped-compatible event union with each installed Python SDK."""
import json
import os
from pathlib import Path
import ssl
import sys
import openai

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools.serve_responses.compact_client import CompatibleStreamEvent

plan = json.load(sys.stdin)
tls = ssl.create_default_context(cafile=plan['ca'])
with openai.DefaultHttpxClient(verify=tls,trust_env=False,timeout=35) as http:
    sdk = openai.OpenAI(base_url=plan['base'],api_key=os.environ['Q4T_SHELL_TEST_KEY'],
                        max_retries=0,http_client=http)
    raw = sdk.responses.with_raw_response.retrieve(plan['id'],stream=True,
                                                   extra_query={'include_obfuscation':'false'})
    events = []
    with raw.parse(to=openai.Stream[CompatibleStreamEvent]) as items:
        for item in items:
            if item.type.startswith('response.shell_call_output_content.'):
                events.append(item.model_dump(exclude_unset=True))
            if item.type == 'response.completed':
                identity = item.response.id
print(json.dumps(dict(version=openai.__version__,id=identity,events=events)))
