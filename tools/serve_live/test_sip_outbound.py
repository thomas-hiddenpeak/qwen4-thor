"""Telephone signaling and bidirectional SRTP against an isolated local carrier."""
import base64
import hashlib
import re
import ipaddress
import json
import os
from pathlib import Path
import secrets
import select
import shutil
import socket
import ssl
import struct
import subprocess
import time
import tempfile
import unittest
from urllib.request import parse_http_list, parse_keqv_list

WORKER = os.environ.get('Q4T_SIP_WORKER')
MEDIA_WORKER = os.environ.get('Q4T_SIP_MEDIA_WORKER')
IP = os.environ.get('Q4T_ISOLATED_SIP_ADDRESS')
if IP and WORKER and MEDIA_WORKER:
    from tools.serve_live.test_sip_media import Codec, MediaFixture, energy, tone
else:
    class MediaFixture:
        """Load the SRTP test dependency only for an isolated media run."""

class Carrier:
    def __init__(self, connection):
        self.socket = connection
        self.reader = connection.makefile('rb')

    def read(self):
        start = self.reader.readline(4096).decode().strip()
        if not start:
            raise EOFError('carrier received no SIP message')
        headers = {}
        while True:
            line = self.reader.readline(8192)
            if line == b'\r\n':
                break
            if not line or b':' not in line:
                raise ValueError('incomplete SIP header')
            key, value = line.decode().strip().split(':', 1)
            headers[key.lower()] = value.strip()
        count = int(headers['content-length'])
        if not 0 <= count <= 65535:
            raise ValueError('invalid SIP length')
        return start, headers, self.reader.read(count)

    def send(self, start, headers, body=b''):
        fields = [start, *(k + ': ' + v for k, v in headers.items()),
                  f'Content-Length: {len(body)}', '', '']
        self.socket.sendall('\r\n'.join(fields).encode() + body)

    def response(self, req, status, *, extra=None, body=b''):
        _, headers, _ = req
        fields = {k: headers[k] for k in ('via', 'from', 'to', 'call-id', 'cseq')}
        if ';tag=' not in fields['to']:
            fields['to'] += ';tag=carrier-answer'
        fields.update(extra or {})
        self.send(f'SIP/2.0 {status}', fields, body)

class StreamParserTest(unittest.TestCase):
    def test_native_sip_stream_contract(self):
        root = Path(__file__).resolve().parents[2]
        build = root / '.q4t-work'
        build.mkdir(exist_ok=True)
        cxx = os.environ.get('CXX') or shutil.which('g++-14') or 'c++'
        with tempfile.TemporaryDirectory(dir=build) as tmp:
            program = Path(tmp) / 'sip-stream'
            subprocess.run([cxx, '-std=c++23', '-Wall', '-Wextra', '-Werror',
                            '-Isrc/service', '-Iinclude', 'tests/live_sip_message.cpp',
                            'src/service/live_sip_invite.cpp', 'src/service/live_sip_digest.cpp',
                            '-l:libcrypto.so.3', '-o', program], cwd=root, check=True, timeout=90)
            subprocess.run([program], cwd=root, check=True, timeout=10)


@unittest.skipUnless(IP and WORKER and MEDIA_WORKER, 'isolated carrier and two native workers required')
class DialTest(MediaFixture, unittest.TestCase):
    carrier_ip = IP

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        interfaces = json.loads(subprocess.check_output(['ip', '-j', 'address']))
        if (not ipaddress.ip_address(IP).is_global or
            [x['ifname'] for x in interfaces] != ['lo'] or
            not any(entry['local'] == IP for entry in interfaces[0]['addr_info']) or
            subprocess.check_output(['ip', 'route', 'show', 'default']).strip() or
            subprocess.check_output(['ip', '-6', 'route', 'show', 'default']).strip()):
            raise RuntimeError('carrier requires an isolated loopback-only network namespace')
        cls.temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2]/'.q4t-work')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.cert, cls.keyfile = (Path(cls.temp.name)/n for n in ('cert.pem','key.pem'))
        subprocess.run(['openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256',
                        '-nodes','-keyout',cls.keyfile,'-out',cls.cert,'-subj','/CN=carrier',
                        '-addext','subjectAltName=IP:'+IP,'-days','1'],check=True,capture_output=True)

    def setUp(self):
        super().setUp()
        self.listener = self.stack.enter_context(socket.socket())
        self.listener.settimeout(4)
        self.listener.bind((IP,0))
        self.listener.listen(1)
        self.port = self.listener.getsockname()[1]
        self.password = secrets.token_hex(16)
        self.contact = f'sips:phone@{IP}:{self.port}'

    def launch(self, host=None, trusted=True, clock=None):
        parent, child = socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        self.signal = self.stack.enter_context(parent)
        self.signal.settimeout(5)
        env = {'LC_ALL':'C', 'SSL_CERT_FILE':str(self.cert)} if trusted else {'LC_ALL':'C'}
        if clock:
            env.update(clock)
        with child:
            self.dial = subprocess.Popen([WORKER,'--dial',str(child.fileno())],env=env,
                                         pass_fds=(child.fileno(),))
        def stop():
            if self.dial.poll() is None:
                self.dial.kill()
            self.dial.wait(3)
        self.stack.callback(stop)
        self.assertEqual(self.signal.recv(256),b'DIAL/2')
        self.signal.sendall(f'D{host or IP}\n{self.port}\n+12025550143\n+12025550144\naccount\n{self.password}'.encode())

    def connect(self):
        connection = self.stack.enter_context(self.listener.accept()[0])
        connection.settimeout(5)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.cert,self.keyfile)
        self.wire = Carrier(self.stack.enter_context(ctx.wrap_socket(connection,server_side=True)))
        self.stack.callback(self.wire.reader.close)
        local = self.signal.recv(96)
        self.assertEqual(local, b'L' + IP.encode())
        self.local_offer = self.propose()
        self.signal.send(b'P' + self.local_offer)

    def propose(self):
        clock = getattr(self, 'media_clock', {})
        self.start(ip=IP, peer='offer', env={**os.environ, **clock})
        proposal = self.owner.recv(65536)
        self.assertEqual(proposal[:1], b'O')
        sdp = proposal[1:]
        self.assertIn(b'RTP/SAVP 111 0 8', sdp)
        self.assertIn(b'a=crypto:7 AES_CM_128_HMAC_SHA1_80 inline:', sdp)
        self.assertIn(b'a=rtcp-mux\r\n', sdp)
        return sdp

    def request(self, method):
        req = self.wire.read()
        self.assertEqual(req[0].split()[0],method)
        self.assertTrue(req[1]['via'].startswith('SIP/2.0/TLS '))
        self.assertNotIn(self.password,str(req))
        return req

    def digest(self, invite, header, algorithm, nonce, qop):
        auth = invite[1][header]
        self.assertTrue(auth.startswith('Digest '))
        auth = parse_keqv_list(parse_http_list(auth[7:]))
        uri = invite[0].split()[1]
        self.assertEqual((auth['uri'],auth['username'],auth['realm'],auth['qop'],auth['nonce']),
                         (uri,'account','local',qop,nonce))
        def hash_text(value):
            return hashlib.new(algorithm,value.encode()).hexdigest()
        a1 = hash_text(f'account:local:{self.password}')
        entity = hashlib.new(algorithm, invite[2]).hexdigest()
        a2 = hash_text(invite[0].split()[0]+':'+uri+(':'+entity if qop=='auth-int' else ''))
        expected=hash_text(':'.join((a1,nonce,auth['nc'],auth['cnonce'],qop,a2)))
        self.assertEqual(auth['response'],expected)

    def challenged(self, previous, code, nonce):
        method = previous[0].split()[0]
        proxy = code == 407
        challenge = 'Proxy-Authenticate' if proxy else 'WWW-Authenticate'
        header = 'proxy-authorization' if proxy else 'authorization'
        algorithm = 'SHA-256' if proxy else 'SHA-512-256'
        qop = 'auth' if proxy else 'auth-int'
        auth = {challenge: f'Digest realm="local", nonce="{nonce}", algorithm={algorithm}, qop="{qop}"'}
        self.wire.response(previous, str(code)+' Authenticate', extra=auth)
        retried = self.request(method)
        self.assertEqual(retried[0], previous[0])
        self.assertEqual(retried[2], previous[2])
        for key in ('to', 'from', 'call-id'):
            self.assertEqual(retried[1][key], previous[1][key])
        self.assertNotEqual(retried[1]['via'], previous[1]['via'])
        self.assertEqual(int(retried[1]['cseq'].split()[0]),
                         int(previous[1]['cseq'].split()[0])+1)
        self.digest(retried, header, 'sha256' if proxy else 'sha512_256', nonce, qop)
        return retried

    def test_authentication_ringing_and_remote_busy(self):
        self.launch()
        self.connect()
        first = self.request('INVITE')
        self.assertNotIn('authorization',first[1])
        current = first
        for code,challenge,algorithm,nonce,qop in (
            (407,'Proxy-Authenticate','SHA-256','edge','auth'),
            (401,'WWW-Authenticate','SHA-512-256','registrar','auth-int')):
            self.wire.response(current,str(code)+' Authenticate',extra={challenge:
                f'Digest realm="local", nonce="{nonce}", algorithm={algorithm}, qop="{qop}"'})
            ack = self.request('ACK')
            self.assertEqual(ack[1]['via'],current[1]['via'])
            current = self.request('INVITE')
            self.assertEqual(first[1]['call-id'],current[1]['call-id'])
            self.assertTrue(current[2] == first[2] == self.local_offer, 'authenticated offer changed')
        self.digest(current,'proxy-authorization','sha256','edge','auth')
        self.digest(current,'authorization','sha512_256','registrar','auth-int')
        self.wire.response(current,'180 Ringing')
        self.assertEqual(self.signal.recv(48),b'R')
        self.wire.response(current,'180 Ringing')
        self.wire.response(current,'486 Busy Here')
        self.request('ACK')
        self.assertEqual(self.signal.recv(96),b'Fsip_busy')
        self.assertEqual(self.dial.wait(4),1)

    def test_repeated_rejected_credentials_end_without_redial(self):
        self.launch()
        self.connect()
        invite = self.request('INVITE')
        auth = {'WWW-Authenticate':'Digest realm="local", nonce="single", algorithm=SHA-256, qop="auth"'}
        self.wire.response(invite, '401 Unauthorized', extra=auth)
        self.request('ACK')
        retry = self.request('INVITE')
        self.digest(retry, 'authorization', 'sha256', 'single', 'auth')
        self.wire.response(retry, '401 Unauthorized', extra=auth)
        self.request('ACK')
        self.assertEqual(self.signal.recv(96), b'Fsip_authentication_failed')
        self.assertEqual(self.dial.wait(4), 1)
        self.assertEqual(self.wire.reader.read(1), b'')

    def test_declared_oversize_response_rejected_before_body(self):
        self.launch()
        self.connect()
        self.request('INVITE')
        self.wire.socket.sendall(b'SIP/2.0 200 OK\r\nContent-Length: 49153\r\n\r\n')
        self.assertTrue(select.select([self.signal], [], [], 1)[0])
        self.assertEqual(self.signal.recv(96), b'Fsip_invalid_response')
        self.assertEqual(self.dial.wait(4), 1)

    def test_control_cancels_the_actual_invite(self):
        self.launch()
        self.connect()
        invite=self.request('INVITE')
        self.wire.response(invite,'180 Ringing')
        self.assertEqual(self.signal.recv(64),b'R')
        self.signal.send(b'H')
        cancel=self.request('CANCEL')
        self.assertEqual((cancel[1]['via'],cancel[1]['call-id']),
                         (invite[1]['via'],invite[1]['call-id']))
        self.wire.response(cancel,'200 OK')
        self.wire.response(invite,'487 Request Terminated')
        self.request('ACK')
        self.assertEqual(self.signal.recv(64),b'B')
        self.assertEqual(self.dial.wait(4),0)

    def test_srtp_two_way_audio_transfer_and_bye(self):
        self.launch()
        self.connect()
        invite=self.request('INVITE')
        self.wire.response(invite,'180 Ringing')
        self.assertEqual(self.signal.recv(64),b'R')
        answer=self.offer('OPUS',False).encode()
        self.wire.response(invite,'200 OK',extra={'Contact':'<'+self.contact+'>',
                                                  'Content-Type':'application/sdp'},body=answer)
        self.assertTrue(invite[2] == self.local_offer)
        ack=self.request('ACK')
        self.assertEqual(ack[2], b'')
        self.wire.response(invite,'200 OK',extra={'Contact':'<'+self.contact+'>',
                                                  'Content-Type':'application/sdp'},body=answer)
        self.assertEqual(self.request('ACK')[2], b'')
        description=self.signal.recv(65536)
        local,remote,content=description[1:].split(b'\n',2)
        self.assertTrue((description[:1],local,remote,content)==(b'N',IP.encode(),IP.encode(),answer))
        self.owner.send(b'A'+remote+b'\n'+content)
        self.assertEqual(self.owner.recv(32),b'S')
        self.read_answer(invite[2])
        self.signal.send(b'C')
        self.assertEqual(self.signal.recv(48),b'V')
        self.activate()
        self.verify_audio('OPUS',False)
        self.signal.send(b'Ttel:+12025550145')
        refer=self.request('REFER')
        # A challenge in another dialog cannot cause a second transfer.
        self.wire.response(refer, '407 Authenticate', extra={
            'to': refer[1]['to'].replace('tag=carrier-answer','tag=unrelated'),
            'Proxy-Authenticate':'Digest realm="local", nonce="wrong", algorithm=SHA-256, qop="auth"'})
        refer=self.challenged(refer, 407, 'transfer-proxy')
        refer=self.challenged(refer, 401, 'transfer-carrier')
        self.digest(refer, 'proxy-authorization', 'sha256', 'transfer-proxy', 'auth')
        self.assertEqual(refer[1]['refer-to'],'<tel:+12025550145>')
        self.wire.response(refer,'202 Accepted')
        self.wire.send('NOTIFY '+invite[1]['contact'].strip('<>')+' SIP/2.0',
                       {'Via':f'SIP/2.0/TLS {IP}:{self.port};branch=z9hG4bKnotice',
                        'From':ack[1]['to'],'To':ack[1]['from'],'Call-ID':ack[1]['call-id'],
                        'CSeq':'9 NOTIFY','Event':'refer;id='+refer[1]['cseq'].split()[0],
                        'Subscription-State':'terminated;reason=noresource',
                        'Content-Type':'message/sipfrag'},b'SIP/2.0 200 OK\r\n')
        self.assertTrue(self.wire.read()[0].startswith('SIP/2.0 200 '))
        self.assertEqual(self.signal.recv(48),b'T1')
        self.signal.send(b'H')
        bye=self.request('BYE')
        bye=self.challenged(bye, 401, 'hangup-carrier')
        self.digest(bye, 'proxy-authorization', 'sha256', 'transfer-proxy', 'auth')
        self.wire.response(bye,'200 OK')
        self.assertEqual(self.signal.recv(48),b'B')
        self.assertEqual(self.dial.wait(4),0)
        self.drain()

    def test_two_hours_of_connected_media_end_with_acknowledged_bye(self):
        # Only these two ordinary child processes see the test clock. Both
        # peers and the test deadline keep real time and exchange real SRTP.
        import struct
        fixture = Path(__file__).with_name('sip_clock_fixture.cpp')
        with tempfile.TemporaryDirectory(dir=self.temp.name) as work:
            library = Path(work) / 'clock.so'
            clock_file = Path(work) / 'offset'
            subprocess.run(['c++', '-std=c++23', '-Wall', '-Wextra', '-Werror',
                            '-shared', '-fPIC', str(fixture), '-o', str(library)],
                           check=True)
            with clock_file.open('xb') as clock:
                def advance(seconds):
                    self.assertEqual(os.pwrite(clock.fileno(), struct.pack('=q', seconds), 0), 8)
                advance(0)
                self.media_clock = {'LD_PRELOAD':str(library), 'Q4T_TEST_SIP_CLOCK':str(clock_file)}
                self.launch(clock=self.media_clock)
                self.connect()
                invite = self.request('INVITE')
                self.wire.response(invite, '180 Ringing')
                self.assertEqual(self.signal.recv(8), b'R')
                advance(130)
                answer = self.offer('PCMU', False).encode()
                self.wire.response(invite, '200 OK', extra={
                    'Contact':'<'+self.contact+'>','Content-Type':'application/sdp'}, body=answer)
                self.request('ACK')
                desc = self.signal.recv(65536)
                self.assertEqual(desc[:1], b'N')
                _, remote, sdp = desc[1:].split(b'\n', 2)
                self.owner.send(b'A' + remote + b'\n' + sdp)
                self.assertEqual(self.owner.recv(8), b'S')
                self.read_answer(invite[2])
                # Pause media activation within the media worker's 35s startup
                # guard. Ring and negotiation must not use connected audio time.
                advance(147)
                self.signal.send(b'C')
                self.assertEqual(self.signal.recv(8), b'V')
                self.activate()
                advance(147 + 3601)
                self.signal.send(b'Ttel:+12025550145')
                self.wire.response(self.request('REFER'), '486 Busy Here')
                self.assertEqual(self.signal.recv(8), b'T0')
                advance(147 + 7190)
                self.verify_audio('PCMU', False)
                advance(147 + 7201)
                bye = self.request('BYE')
                self.wire.response(bye, '200 OK')
                self.assertEqual(self.signal.recv(8), b'B')
                self.assertEqual(self.dial.wait(3), 0)
                self.drain()

    def test_delayed_offer_retry_uses_new_key_and_same_call(self):
        self.launch()
        self.connect()
        early = self.request('INVITE')
        self.wire.response(early, '100 Trying')
        self.wire.response(early, '488 Not Acceptable Here')
        self.assertEqual(self.request('ACK')[2], b'')
        retry = self.request('INVITE')
        self.assertEqual(retry[2], b'')
        self.assertEqual(retry[1]['call-id'], early[1]['call-id'])
        self.assertNotEqual(retry[1]['via'], early[1]['via'])
        self.assertEqual(int(retry[1]['cseq'].split()[0]), int(early[1]['cseq'].split()[0])+1)
        offer = self.offer('PCMA', True).encode()
        self.wire.response(retry, '200 OK', extra={'Contact': '<'+self.contact+'>',
                                                  'Content-Type': 'application/sdp'}, body=offer)
        description = self.signal.recv(65536)
        self.assertTrue(description == b'O'+IP.encode()+b'\n'+IP.encode()+b'\n'+offer)
        self.owner.send(b'O'+IP.encode()+b'\n'+offer)
        answer = self.owner.recv(65536)
        self.assertEqual(answer[:1], b'A')
        self.signal.send(answer)
        ack = self.request('ACK')
        self.assertTrue(ack[2] == answer[1:])
        key = lambda s: re.search(rb' inline:([^\r\n]+)', s)[1]
        self.assertTrue(key(ack[2]) != key(early[2]), 'fresh key for the accepted exchange')
        self.read_answer(ack[2], True)
        self.assertEqual(self.signal.recv(32), b'V')
        self.activate()
        self.verify_audio('PCMA', True)
        self.signal.send(b'H')
        self.wire.response(self.request('BYE'), '200 OK')
        self.assertEqual(self.signal.recv(32), b'B')
        self.drain()

    def test_ringing_rejection_never_redials(self):
        self.launch()
        self.connect()
        first = self.request('INVITE')
        self.wire.response(first, '180 Ringing')
        self.assertEqual(self.signal.recv(32), b'R')
        self.wire.response(first, '488 Not Acceptable Here')
        self.request('ACK')
        self.assertEqual(self.signal.recv(80), b'Fsip_call_rejected')
        self.assertEqual(self.dial.wait(4), 1)
        self.assertEqual(self.wire.reader.read(1), b'')

    def test_only_one_delayed_offer_retry(self):
        self.launch()
        self.connect()
        first = self.request('INVITE')
        self.wire.response(first, '415 Unsupported Media Type')
        self.request('ACK')
        retry = self.request('INVITE')
        self.assertEqual(retry[2], b'')
        self.wire.response(retry, '488 Not Acceptable Here')
        self.request('ACK')
        self.assertEqual(self.signal.recv(80), b'Fsip_call_rejected')
        self.assertEqual(self.dial.wait(4), 1)
        self.assertEqual(self.wire.reader.read(1), b'')

    def test_provisional_answer_is_bound_to_the_confirmed_dialog(self):
        self.launch()
        self.connect()
        invite = self.request('INVITE')
        answer = self.offer('PCMU', True).encode()
        self.wire.response(invite, '183 Session Progress', extra={'Content-Type': 'application/sdp'},
                           body=answer)
        self.wire.response(invite, '200 OK', extra={'Contact': '<'+self.contact+'>'})
        self.assertEqual(self.request('ACK')[2], b'')
        self.assertTrue(self.signal.recv(65536) == b'N'+IP.encode()+b'\n'+IP.encode()+b'\n'+answer)
        self.owner.send(b'A'+IP.encode()+b'\n'+answer)
        self.assertEqual(self.owner.recv(32), b'S')
        self.signal.send(b'C')
        self.assertEqual(self.signal.recv(32), b'V')
        self.read_answer(invite[2], True)
        self.activate()
        self.verify_audio('PCMU', True)
        self.signal.send(b'Ttel:+12025550145')
        attempt = self.challenged(self.request('REFER'), 407, 'denied-transfer')
        self.wire.response(attempt, '407 Authenticate', extra={
            'Proxy-Authenticate':'Digest realm="local", nonce="denied-transfer", algorithm=SHA-256, qop="auth"'})
        self.assertEqual(self.signal.recv(32), b'T0')
        # A failed transfer leaves the negotiated call available for hangup.
        self.signal.send(b'H')
        self.wire.response(self.request('BYE'), '200 OK')
        self.assertEqual(self.signal.recv(32), b'B')
        self.drain()

    def test_different_dialog_cannot_supply_final_answer(self):
        self.launch()
        self.connect()
        invite = self.request('INVITE')
        self.wire.response(invite, '183 Session Progress', extra={'Content-Type': 'application/sdp'},
                           body=self.offer('OPUS', False).encode())
        self.wire.response(invite, '200 OK', extra={'Contact': '<'+self.contact+'>',
                                                   'to': invite[1]['to']+';tag=other'})
        self.assertEqual(self.request('ACK')[2], b'')
        self.request('BYE')
        self.assertEqual(self.signal.recv(96), b'Fsip_media_negotiation_failed')

    def test_answer_keeps_two_speech_payloads_and_remote_switches(self):
        proposal = self.propose()
        answer = self.offer('PCMA', True).replace('RTP/SAVP 8', 'RTP/SAVP 8 0')
        answer += 'a=rtpmap:0 PCMU/8000\r\n'
        self.owner.send(b'A'+IP.encode()+b'\n'+answer.encode())
        self.assertEqual(self.owner.recv(32), b'S')
        self.read_answer(proposal, True)
        self.activate()
        # The first answer format is our transmit codec; the carrier may
        # switch between both agreed formats on the same authenticated SSRC.
        pkts = 0
        for name, hz in [('PCMA', 440), ('PCMU', 920)]:
            codec = Codec(name, self.stack.callback)
            pcm = bytearray()
            for frame in range(42):
                data = codec.encode(tone(hz, codec.rate, frame))
                msg = struct.pack('!BBHII', 128, codec.pt, 1000+pkts,
                                  32000+pkts*160, 0x11223344)
                self.rtp.sendto(self.send.protect(msg+data), self.target)
                pkts += 1
                self.owner.send(b'P'+tone(720, 24000, frame))
                until = time.monotonic()+.02
                while time.monotonic() < until:
                    ready = select.select([self.rtp, self.owner], [], [],
                                          max(0, until-time.monotonic()))[0]
                    for sock in ready:
                        data = sock.recv(65536)
                        if sock is self.owner:
                            self.assertEqual(data[:1], b'P')
                            pcm.extend(data[1:])
                        elif not 192 <= data[1] <= 223:
                            self.assertEqual(self.receive.unprotect(data)[1]&127, 8)
            self.assertGreaterEqual(len(pcm), 12000)
            self.assertGreater(energy(pcm[-10000:], 24000, hz), 5000)
        self.drain()

    def test_declines_answers_outside_local_offer(self):
        for case in ('new-pt', 'mapping', 'duplicate-map', 'crypto-tag', 'extra-crypto',
                     'reflected-key', 'new-media', 'external-address', 'cleartext', 'extra-events'):
            with self.subTest(case=case):
                sent = self.propose()
                key = re.search(rb' inline:([^\r\n]+)', sent)[1]
                self.assertEqual(len(base64.b64decode(key, validate=True)), 30)
                answer = self.offer('OPUS', False).encode()
                if case == 'new-pt': answer = answer.replace(b'RTP/SAVP 111', b'RTP/SAVP 111 123')
                elif case == 'mapping': answer = answer.replace(b'48000/2', b'48000/1')
                elif case == 'duplicate-map': answer += b'a=rtpmap:111 OPUS/48000/2\r\n'
                elif case == 'crypto-tag': answer = answer.replace(b'crypto:7', b'crypto:8')
                elif case == 'extra-crypto': answer += re.search(rb'a=crypto:7[^\r]+\r\n', answer)[0].replace(b':7', b':8')
                elif case == 'reflected-key': answer = re.sub(rb' inline:[^\r\n]+', b' inline:'+key, answer)
                elif case == 'new-media': answer += b'm=video 0 RTP/SAVP 110\r\n'
                elif case == 'external-address': answer = answer.replace(b'c=IN IP4 '+IP.encode(), b'c=IN IP4 127.0.0.1')
                elif case == 'cleartext': answer = answer.replace(b'RTP/SAVP', b'RTP/AVP')
                elif case == 'extra-events':
                    answer = answer.replace(b'RTP/SAVP 111', b'RTP/SAVP 111 101')
                    answer += b'a=rtpmap:101 telephone-event/8000\r\na=fmtp:101 16-31\r\n'
                self.owner.send(b'A'+IP.encode()+b'\n'+answer)
                self.assertEqual(self.owner.recv(32), b'I')
                self.assertEqual(self.proc.wait(4), 1)

    def test_rejects_private_destination(self):
        self.launch(host='127.0.0.1')
        self.assertEqual(self.signal.recv(96),b'Fsip_provider_unreachable')
        self.assertFalse(select.select([self.listener],[],[],0)[0])

    def test_untrusted_carrier_receives_no_sip_credentials(self):
        self.launch(trusted=False)
        with self.assertRaises(ssl.SSLError):
            self.connect()
        self.assertEqual(self.signal.recv(96),b'Fsip_provider_unreachable')
