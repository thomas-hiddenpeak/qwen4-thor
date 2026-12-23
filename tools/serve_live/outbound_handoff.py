"""Exercise a scoped outgoing call and retrieve its real stereo recording."""
import array
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import http.client
import io
import json
import re
import secrets
import select
import socket
import ssl
import struct
import time
import wave

from tools.serve_live.test_sip_outbound import Carrier
from tools.serve_service.package import require

ADDRESS = '93.184.216.34'
TONES = {'alpha': (440, 720), 'beta': (620, 860)}
LIMIT = {'primary': 5, 'light': 7}
RECEIPT = 'outbound-sip-handoff.json'


def strong_tone(raw, rate, wanted, other):
    from tools.serve_live.test_sip_media import energy
    width = rate // 10 * 2
    scores = [(energy(raw[i:i+width], rate, wanted), energy(raw[i:i+width], rate, other))
              for i in range(0, len(raw)-width+1, width//2)]
    require(scores, 'No complete 100 ms audio window')
    peak, cross = max(scores)
    require(peak > 5000 and cross < 1600, f'Unexpected {wanted} Hz audio channel')
    return dict(hz=wanted, peak=round(peak), cross=round(cross))


def execute(port, ca, keys, owner, carrier, budget, progress_log, previous=None, *, recording=True):
    import websocket
    from tools.serve_live.test_sip_media import Codec, SUITE, session, tone

    other = 'beta' if owner == 'alpha' else 'alpha'
    incoming, outgoing = TONES[owner]
    requests = []
    events = []
    ctx = ssl.create_default_context(cafile=ca) if ca is not None else None
    started = time.monotonic()

    def mark(event, **data):
        with progress_log.open('a') as output:
            output.write(json.dumps(dict(event=event, seconds=time.monotonic()-started, **data))+'\n')

    def request(method, path, client, code, body=None):
        budget()
        begin = time.monotonic()
        timeout = 60 if path.endswith('/hangup') else 10
        conn = (http.client.HTTPSConnection('127.0.0.1', port, context=ctx, timeout=timeout)
                if ctx else http.client.HTTPConnection('127.0.0.1', port, timeout=timeout))
        try:
            conn.request(method, path, json.dumps(body) if body is not None else None, {
                'Authorization': 'Bearer '+keys[client], 'Content-Type': 'application/json'})
            response = conn.getresponse()
            data = response.read((2 << 20)+1)
            mark('http', method=method, path=path, client=client, status=response.status,
                 elapsed_ms=round((time.monotonic()-begin)*1000))
            require(response.status == code and len(data) <= 2 << 20,
                    f'{method} {path} expected {code}, received {response.status}')
            if code == 200 and method == 'GET':
                require(response.getheader('Content-Type').split(';')[0] == 'audio/wav', 'WAV response')
            requests.append(dict(client=client, method=method, path=path, status=code,
                                 request_id=response.getheader('x-request-id')))
            return data
        finally:
            conn.close()

    restored = None
    if previous is not None:
        path = '/v1/live/sessions/'+previous['session_id']+'/content'
        request('GET', path, owner, 404)
        if recording:
            wav = request('GET', path, other, 200)
            restored = dict(session_id=previous['session_id'], sha256=hashlib.sha256(wav).hexdigest(),
                            size=len(wav))
            require(restored['sha256'] == previous['recording']['sha256'] and
                    restored['size'] == previous['recording']['size'], 'Previous client recording differs')
        else:
            request('GET', path, other, 404)
            restored = dict(session_id=previous['session_id'], owner_status=404)

    with ExitStack() as stack:
        listener = stack.enter_context(socket.socket())
        listener.settimeout(8)
        listener.bind((ADDRESS, 0))
        listener.listen(1)
        authority = f'{ADDRESS}:{listener.getsockname()[1]}'
        trunk = dict(provider_url='sips:'+authority, caller_number='+12025550144',
                     auth=dict(type='digest', username='fixture', password=secrets.token_hex(24)))
        body = dict(session=dict(model='qwen3.8-flash-next', store=True),
                    transport=dict(type='sip', destination='+12025550143', trunk=trunk))
        denied = None
        if not recording:
            reply = json.loads(request('POST', '/v1/live/sessions', owner, 403, body))['error']
            denied = {key:reply.get(key) for key in ('code','param')}
            require(denied == dict(code='live_recording_disabled', param='session.store'),
                    'Recording permission must be checked before dialing')
            if previous is None:
                del body['session']['store']
            else:
                body['session']['store'] = False
        created = json.loads(request('POST', '/v1/live/sessions', owner, 201, body))
        ident = created['session']['id']
        require(re.fullmatch(r'live_[a-f0-9]{32}', ident) and
                created == dict(session=dict(id=ident), transport=dict(type='sip')), 'Outgoing create receipt')
        path = '/v1/live/sessions/'+ident
        raw = stack.enter_context(listener.accept()[0])
        raw.settimeout(8)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(carrier/'cert.pem', carrier/'key.pem')
        peer = Carrier(stack.enter_context(tls.wrap_socket(raw, server_side=True)))
        stack.callback(peer.reader.close)
        invite = peer.read()
        require(invite[0].startswith('INVITE sips:+12025550143@') and
                b'RTP/SAVP 111 0 8' in invite[2], 'Initial secure call offer')

        budget()
        scheme = 'wss' if ctx else 'ws'
        ws = websocket.create_connection(f'{scheme}://127.0.0.1:{port}{path}/attach?graceful_close=true',
            header=['Authorization: Bearer '+keys[owner]], timeout=8, suppress_origin=True,
            http_no_proxy=['127.0.0.1'], sslopt=dict(ca_certs=ca, cert_reqs=ssl.CERT_REQUIRED) if ctx else {})
        stack.callback(ws.close, timeout=1)
        require(ws.getstatus() == 101, 'Scoped WebSocket upgrade')
        requests.append(dict(client=owner, method=scheme.upper(), path=path+'/attach', status=101))

        def read_until(kind, consume=None):
            end = time.monotonic()+8
            for _ in range(250):
                require(time.monotonic() < end, 'Event deadline for '+kind)
                raw_event = ws.recv()
                require(isinstance(raw_event, str) and 0 < len(raw_event) <= 1 << 19, 'Bounded WSS event')
                event = json.loads(raw_event)
                require(event['type'] != 'error', 'Unexpected Live error')
                if consume is not None:
                    consume(event)
                if event['type'] == kind:
                    return event
            raise RuntimeError('Missing '+kind)

        def progress(kind):
            event = read_until(kind)
            require(event.get('session_id') == ident and re.fullmatch(r'event_[a-f0-9]{32}', event['event_id']),
                    'Carrier event ownership')
            events.append(dict(type=kind, id=event['event_id']))
        peer.response(invite, '180 Ringing')
        progress('transport.ringing')
        rtp = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        rtcp = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        rtp.bind((ADDRESS, 0))
        rtcp.bind((ADDRESS, 0))
        key = secrets.token_bytes(30)
        answer = (f'v=0\r\no=- 1 1 IN IP4 {ADDRESS}\r\ns=local\r\nc=IN IP4 {ADDRESS}\r\nt=0 0\r\n'
                  f'm=audio {rtp.getsockname()[1]} RTP/SAVP 0\r\na=rtpmap:0 PCMU/8000\r\n'
                  f'a=rtcp:{rtcp.getsockname()[1]} IN IP4 {ADDRESS}\r\n'
                  f'a=crypto:7 {SUITE} inline:{base64.b64encode(key).decode()}\r\n').encode()
        receive = session(base64.b64decode(re.search(rb' inline:([^\r\n]+)',invite[2])[1],validate=True), True)
        send = session(key, False)
        target = (ADDRESS, int(re.search(rb'm=audio (\d+) RTP/SAVP', invite[2])[1]))
        contact = 'sips:phone@'+authority
        peer.response(invite,'200 OK',extra={'Contact':'<'+contact+'>','Content-Type':'application/sdp'},body=answer)
        ack = peer.read()
        require(ack[0].startswith('ACK '+contact) and not ack[2], 'Carrier ACK after answer')
        mark('carrier_ack')
        progress('transport.answered')

        fixture = b''.join(tone(outgoing, 24000, i) for i in range(30))
        ws.send(json.dumps(dict(type='session.output_audio.fixture.play', event_id='capacity-audio',
                                audio=base64.b64encode(fixture).decode())))
        played = read_until('session.output_audio.fixture.played')
        require(played.get('client_event_id') == 'capacity-audio', 'Fixture receipt')
        codec = Codec('PCMU', stack.callback)
        decoded = bytearray()
        until = time.monotonic()+5
        while len(decoded) < 6400 and time.monotonic() < until:
            if select.select([rtp], [], [], 0.1)[0]:
                packet = receive.unprotect(rtp.recv(65535))
                require(packet[1]&127 == 0 and not packet[0]&16, 'PCMU payload')
                decoded.extend(codec.decode(packet[12+4*(packet[0]&15):]))
        delivered = strong_tone(decoded, 8000, outgoing, incoming)
        for i in range(35):
            packet = struct.pack('!BBHII',128,0,3500+i,44000+160*i,0x11223344)
            rtp.sendto(send.protect(packet+codec.encode(tone(incoming,8000,i))),target)
            time.sleep(.02)
        received = bytearray()
        def collect(event):
            if event['type'] == 'session.input_audio.append':
                received.extend(base64.b64decode(event['audio'], validate=True))
        deadline = time.monotonic()+6
        while len(received) < 16000:
            require(time.monotonic() < deadline, 'Incoming audio deadline')
            read_until('session.input_audio.append', collect)
        observed = strong_tone(received, 24000, incoming, outgoing)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(request, 'POST', path+'/hangup', owner, 200, {})
            bye = peer.read()
            require(bye[0].startswith('BYE '+contact), 'Owner hangup reached carrier')
            peer.response(bye, '200 OK')
            mark('carrier_bye_200')
            require(not pending.result(60), 'Hangup response')
        read_until('session.closed')

    request('GET', path+'/content', other, 404)
    row = dict(owner=owner, session_id=ident, requests=requests, events=events,
               carrier=['INVITE','180','200','ACK','BYE','200'], received=observed, sent=delivered,
               previous=restored)
    if not recording:
        request('GET', path+'/content', owner, 404)
        return dict(row, recording=None, recording_denied=denied)
    wav = request('GET', path+'/content', owner, 200)
    with wave.open(io.BytesIO(wav)) as stream:
        frames = stream.getnframes()
        require(stream.getparams()[:3] == (2,2,24000) and len(wav) == 44+frames*4, 'Stereo recording')
        samples = array.array('h')
        samples.frombytes(stream.readframes(frames))
    left, right = samples[::2].tobytes(), samples[1::2].tobytes()
    require(fixture in right, 'Stored outgoing PCM changed')
    return dict(row, recording=dict(sha256=hashlib.sha256(wav).hexdigest(), size=len(wav), frames=frames,
                                   left=strong_tone(left,24000,incoming,outgoing),
                                   right=strong_tone(right,24000,outgoing,incoming)))
