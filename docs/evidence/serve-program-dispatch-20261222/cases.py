"""A second read_release call derived from the recorded release query. Never dispatch a tool."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent/'serve-parent-history-20261222'
ISSUED = HERE.parent/'serve-sdk-parsed-20261222'
SCENARIOS = ('resolved','current-replaced','old-result','dispatch-id','echo','seal','old-arguments',
             'duplicate','current-arguments','current-name','no-proof','wrong-value','submitted-value',
             'submitted-parent','leaked','already-confirmed')


def cases():
    recorded = runpy.run_path(str(ISSUED/'cases.py'))['fixtures'](HERE.parent)
    parent = recorded['parent']
    for name, entry in runpy.run_path(str(PARENT/'cases.py'))['cases']():
        key, state, variant = name.split('/')
        if variant != 'next-child':
            continue
        for rule in SCENARIOS if state=='original' else ('resolved','current-arguments','seal'):
            row = deepcopy(entry)
            req,history,events = row['request'],row['history'],row['events']
            reply = events[-1]['response']
            prior = history['inherited']['items']
            assert prior[1:]==parent['output']
            proof = deepcopy(dict(request=recorded['initial'],response_id=parent['id'],response=parent))
            if rule!='no-proof':
                history['program_dispatches'] = [proof]
            if rule=='duplicate':
                history['program_dispatches'].append(deepcopy(proof))
            if rule=='old-result':
                req['input'][0]['output'] = '{"revision":"792"}'
            if rule=='dispatch-id':
                proof['response_id'] = 'resp_unrelated'
            if rule=='echo':
                proof['response']['tools'][1]['output_schema'] = dict(type='string')
            if rule=='seal':
                prior[1]['fingerprint'] += '!'
            if rule=='old-arguments':
                prior[2]['arguments'] = '{ }'
            if rule=='current-replaced':
                # Today's catalog must not override an earlier program.
                req['tools'][1]['output_schema'] = dict(type='string')
                for e in events:
                    if 'response' in e:
                        e['response']['tools'] = deepcopy(req['tools'])
            if rule in ('current-arguments','current-name'):
                field = 'name' if rule=='current-name' else 'arguments'
                value = 'other' if field=='name' else '{"extra":1}'
                for t in [reply['output'][0],events[2]['item'],events[3],events[4]['item']]:
                    t[field] = value
            value = '{"revision":792}'
            row['results'] = {'call_follow':'{"revision":"792"}' if rule=='wrong-value' else value}
            row['confirmed'] = ['call_follow'] if rule=='already-confirmed' else []
            result = dict(type='function_call_output', call_id='call_follow', output=value,
                          caller=dict(type='program',caller_id=prior[1]['call_id']))
            row['expected'] = deepcopy(result)
            if rule=='submitted-value':
                result['output'] = '{"revision":793}'
            if rule=='submitted-parent':
                result['caller']['caller_id'] = 'another_program'
            if key=='previous_response_id':
                body = dict(input=[result],previous_response_id=reply['id'])
            else:
                body = dict(items=[result])
                row['conversation'] = req[key]
            if rule=='leaked':
                body['program_dispatches'] = [proof]
            row['submitted'] = body
            yield '/'.join((key,state,rule)),row
