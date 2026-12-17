"""Public SDK entry points and synthetic arguments. Never submit to a service."""
THREAD = 'beta.threads'
RUN = THREAD+'.runs'
MESSAGE = THREAD+'.messages'
ASSISTANT = 'beta.assistants'
AGENT = 'beta.agents'
AUTO = AGENT+'.automations'
VAULT = AGENT+'.vaults'
CREDENTIAL = VAULT+'.credentials'
TEMPLATE = AGENT+'.environments.templates'
HOOK = 'webhooks'
MODEL = dict(model='q4t')
NAME = dict(name='fixture')
META = dict(metadata={'source':'fixture'})
ACTOR = dict(assistant_id='asst_a')
AUTH = dict(auth=dict(type='static_bearer', token='fixture',
                      mcp_server_url='https://fixture.invalid/mcp'))
SCHEDULE = dict(NAME, type='periodic', expression='0 0 1 1 *', timezone='UTC',
                target=dict(type='existing_session', session_id='session_a',
                            instructions='Return the release number.'))
ENDPOINT = dict(NAME, url='https://fixture.invalid/events', event_types=['batch.failed'])
# Index in the immutable native probe, resource, positional ID, parents, body.
CALLS = {
    0: (THREAD+'.create_and_run', None, {}, ACTOR),
    1: (RUN+'.submit_tool_outputs', 'run_a', dict(thread_id='thread_a'),
        dict(tool_outputs=[dict(tool_call_id='call_a', output='794')])),
    2: (RUN+'.create', 'thread_a', {}, ACTOR),
    3: (RUN+'.update', 'run_a', dict(thread_id='thread_a'), META),
    4: (THREAD+'.create', None, {}, META),
    5: (THREAD+'.update', 'thread_a', {}, META),
    6: (MESSAGE+'.create', 'thread_a', {}, dict(content='release', role='user')),
    7: (MESSAGE+'.update', 'msg_a', dict(thread_id='thread_a'), META),
    8: (ASSISTANT+'.create', None, {}, MODEL),
    9: (ASSISTANT+'.update', 'asst_a', {}, NAME),
    10: (AGENT+'.create', None, {}, MODEL),
    11: (AUTO+'.create', None, {}, SCHEDULE),
    12: (AUTO+'.update', 'automation_a', {}, NAME),
    13: (AUTO+'.pause', 'automation_a', {}, {}),
    14: (AUTO+'.resume', 'automation_a', {}, {}),
    15: (AUTO+'.invocations.create', 'automation_a', {}, {}),
    16: (AGENT+'.update', 'agent_a', {}, NAME),
    17: (VAULT+'.create', None, {}, NAME),
    18: (VAULT+'.update', 'vault_a', {}, NAME),
    19: (CREDENTIAL+'.create', 'vault_a', {}, dict(NAME, **AUTH)),
    20: (CREDENTIAL+'.update', 'cred_a', dict(vault_id='vault_a'), META),
    21: (TEMPLATE+'.create', None, {}, NAME),
    22: (TEMPLATE+'.update', 'environment_template_a', {}, NAME),
    26: (HOOK+'.create', None, {}, ENDPOINT),
    27: (HOOK+'.update', 'whe_a', {}, NAME),
    28: (HOOK+'.test', 'whe_a', {}, dict(event_type='batch.failed')),
    29: (HOOK+'.rotate_secret', 'whe_a', {}, dict(keep_old_secret_active_for_24_hours=True)),
    30: (THREAD+'.delete', 'thread_a', {}, {}),
    31: (MESSAGE+'.delete', 'msg_a', dict(thread_id='thread_a'), {}),
    32: (ASSISTANT+'.delete', 'asst_a', {}, {}),
    33: (AUTO+'.delete', 'automation_a', {}, {}),
    34: (AGENT+'.delete', 'agent_a', {}, {}),
    35: (VAULT+'.delete', 'vault_a', {}, {}),
    36: (CREDENTIAL+'.delete', 'cred_a', dict(vault_id='vault_a'), {}),
    37: (TEMPLATE+'.delete', 'environment_template_a', {}, {}),
    39: (HOOK+'.delete', 'whe_a', {}, {}),
}
