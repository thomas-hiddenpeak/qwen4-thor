"""SDK entry points for the frozen session routes. Offline fixtures only."""
SESSION = {'model': 'gpt-live-1'}
SDP = 'v=0\r\ns=q4t-fixture\r\n'
TRANSPORT = dict(type='webrtc', sdp=SDP)
REFER = dict(target_uri='sip:fixture@q4t.invalid')
NAME = dict(name='fixture')
AUDIO = {'fixture_file': ['fixture.wav', 'audio/wav']}
VIDEO = {'fixture_file': ['fixture.mp4', 'video/mp4']}
CALLS = {
    0: ('videos.create_character', None, {}, dict(**NAME, video=VIDEO)),
    1: ('evals.delete', 'eval_one', {}, {}),
    2: ('evals.runs.delete', 'evalrun_a', dict(eval_id='eval_one'), {}),
    3: ('beta.chatkit.sessions.create', None, {}, dict(user='test', workflow={'id':'agent_a'})),
    4: ('beta.chatkit.threads.delete', 'cthr_a', {}, {}),
    5: ('responses.delete', 'resp_a', {}, {}),
    6: ('audio.voice_consents.create', None, {}, dict(**NAME, language='en', recording=AUDIO)),
    7: ('audio.voice_consents.update', 'cons_a', {}, NAME),
    8: ('audio.voice_consents.delete', 'cons_a', {}, {}),
    9: ('audio.voices.create', None, {}, dict(**NAME, audio_sample=AUDIO, consent='cons_a')),
    10: ('audio.voices.delete', 'voice_a', {}, {}),
    11: ('live.create', None, {}, dict(session=SESSION, transport=TRANSPORT)),
    12: ('live.sessions.reject', 'live_a', {}, dict(status_code=486)),
    13: ('live.sessions.accept', 'live_a', {}, dict(session=SESSION)),
    14: ('live.sessions.hangup', 'live_a', {}, {}),
    15: ('realtime.calls.hangup', 'rtc_a', {}, {}),
    16: ('realtime.client_secrets.create', None, {}, {}),
    17: ('realtime.translations.client_secrets.create', None, {},
         dict(session=dict(model='gpt-realtime-translate'))),
    18: ('beta.realtime.transcription_sessions.create', None, {}, {}),
    19: ('beta.realtime.sessions.create', None, {}, {}),
    20: ('realtime.calls.create', None, {}, dict(sdp=SDP)),
    22: ('realtime.calls.accept', 'rtc_a', {}, dict(type='realtime')),
    23: ('live.sessions.refer', 'live_a', {}, REFER),
    24: ('realtime.calls.refer', 'rtc_a', {}, REFER),
    25: ('realtime.calls.reject', 'rtc_a', {}, {}),
    26: ('live.sessions.fork', 'live_a', {}, dict(transport=TRANSPORT)),
}
