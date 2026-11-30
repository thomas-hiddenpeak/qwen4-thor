"""Telephone signaling and bidirectional SRTP against an isolated local carrier."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import secrets
import select
import socket
import ssl
import subprocess
import tempfile
import unittest
from urllib.request import parse_http_list, parse_keqv_list

WORKER = os.environ.get('Q4T_SIP_WORKER')
MEDIA_WORKER = os.environ.get('Q4T_SIP_MEDIA_WORKER')
IP = os.environ.get('Q4T_ISOLATED_SIP_ADDRESS')
if IP and WORKER and MEDIA_WORKER:
    from tools.serve_live.test_sip_media import MediaFixture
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

    def launch(self, host=None, trusted=True):
        parent, child = socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        self.signal = self.stack.enter_context(parent)
        self.signal.settimeout(5)
        env = {'LC_ALL':'C', 'SSL_CERT_FILE':str(self.cert)} if trusted else {'LC_ALL':'C'}
        with child:
            self.dial = subprocess.Popen([WORKER,'--dial',str(child.fileno())],env=env,
                                         pass_fds=(child.fileno(),))
        def stop():
            if self.dial.poll() is None:
                self.dial.kill()
            self.dial.wait(3)
        self.stack.callback(stop)
        self.assertEqual(self.signal.recv(256),b'DIAL/1')
        self.signal.sendall(f'D{host or IP}\n{self.port}\n+12025550143\n+12025550144\naccount\n{self.password}'.encode())

    def connect(self):
        connection = self.stack.enter_context(self.listener.accept()[0])
        connection.settimeout(5)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.cert,self.keyfile)
        self.wire = Carrier(self.stack.enter_context(ctx.wrap_socket(connection,server_side=True)))
        self.stack.callback(self.wire.reader.close)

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
        a2 = hash_text('INVITE:'+uri+(':'+hash_text('') if qop=='auth-int' else ''))
        expected=hash_text(':'.join((a1,nonce,auth['nc'],auth['cnonce'],qop,a2)))
        self.assertEqual(auth['response'],expected)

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
        self.digest(current,'proxy-authorization','sha256','edge','auth')
        self.digest(current,'authorization','sha512_256','registrar','auth-int')
        self.wire.response(current,'180 Ringing')
        self.assertEqual(self.signal.recv(48),b'R')
        self.wire.response(current,'180 Ringing')
        self.wire.response(current,'486 Busy Here')
        self.request('ACK')
        self.assertEqual(self.signal.recv(96),b'Fsip_busy')
        self.assertEqual(self.dial.wait(4),1)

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
        offer=self.offer('OPUS',False).encode()
        self.wire.response(invite,'200 OK',extra={'Contact':'<'+self.contact+'>',
                                                  'Content-Type':'application/sdp'},body=offer)
        description=self.signal.recv(65536)
        local,remote,content=description[1:].split(b'\n',2)
        self.assertEqual((description[:1],remote,content),(b'O',IP.encode(),offer))
        self.start(ip=local.decode(),peer=IP,outbound=True)
        self.owner.send(b'O'+offer)
        answer=self.owner.recv(65536)
        self.assertEqual(answer[:1],b'A')
        self.signal.send(answer)
        ack=self.request('ACK')
        self.assertEqual(ack[2],answer[1:])
        self.read_answer(ack[2])
        self.assertEqual(self.signal.recv(48),b'V')
        self.activate()
        self.verify_audio('OPUS',False)
        self.signal.send(b'Ttel:+12025550145')
        refer=self.request('REFER')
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
        self.wire.response(bye,'200 OK')
        self.assertEqual(self.signal.recv(48),b'B')
        self.assertEqual(self.dial.wait(4),0)
        self.drain()

    def test_rejects_private_destination(self):
        self.launch(host='127.0.0.1')
        self.assertEqual(self.signal.recv(96),b'Fsip_provider_unreachable')
        self.assertFalse(select.select([self.listener],[],[],0)[0])

    def test_untrusted_carrier_receives_no_sip_credentials(self):
        self.launch(trusted=False)
        with self.assertRaises(ssl.SSLError):
            self.connect()
        self.assertEqual(self.signal.recv(96),b'Fsip_provider_unreachable')
