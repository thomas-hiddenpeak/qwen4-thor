"""Read the original and recovered objects with the installed official Python client."""
from contextlib import ExitStack
import json
import sys

import openai


def main():
    plan = json.load(sys.stdin)
    assert openai.__version__ == plan['python_version']
    with ExitStack() as connections:
        def client(key):
            return connections.enter_context(openai.OpenAI(
                base_url=plan['base'], api_key=key, timeout=30, max_retries=0,
                _strict_response_validation=True,
                http_client=openai.DefaultHttpxClient(trust_env=False)))
        owner = client(plan['key'])
        peer = client(plan['other'])
        original = owner.responses.retrieve(
            plan['parent']['id'], include=['web_search_call.action.sources'])
        result = owner.responses.retrieve(plan['follow']['id'])
        assert original.status == result.status == 'completed'
        assert result.previous_response_id == original.id
        cache = 'in-memory' if openai.__version__ == '2.8.1' else 'in_memory'
        assert original.prompt_cache_retention == result.prompt_cache_retention == cache
        actual = [item.model_dump(mode='json', exclude_unset=True) for item in original.output]
        assert actual == plan['parent']['output']
        assert [item.model_dump(mode='json', exclude_unset=True) for item in result.output] == plan['follow']['output']
        inputs = [item.id for item in owner.responses.input_items.list(original.id).data]
        assert inputs == [item['id'] for item in plan['parentInputs']]
        try:
            peer.responses.retrieve(result.id)
        except openai.NotFoundError as exc:
            assert exc.status_code == 404 and exc.code == 'object_not_found'
        else:
            raise AssertionError('a second customer could read the retained response')
        tail = []
        if plan['phase'] == 'restore':
            seen_terminal = False
            with owner.responses.retrieve(original.id, stream=True,
                    starting_after=plan['last_sequence']-2, include=['web_search_call.action.sources']) as stream:
                for event in stream:
                    tail.append(event.sequence_number)
                    if event.type == 'response.completed':
                        assert event.response.id == original.id and event.response.prompt_cache_retention == cache
                        assert [i.model_dump(mode='json', exclude_unset=True) for i in event.response.output] == actual
                        seen_terminal = True
            assert seen_terminal and tail == [plan['last_sequence']-1, plan['last_sequence']]
        print(json.dumps(dict(tail=tail,strict=True,cache_retention=cache,sdk=openai.__version__,parent_id=original.id,id=result.id,
                              inputs=inputs,peer=404,answer=result.output_text.strip())))


if __name__ == '__main__':
    main()
