"""Replay the Word-to-audio business recorded on both native programs."""
import base64
import copy
import gzip
import hashlib
import io
import json
from pathlib import Path
import unittest
import wave

from tools.examples import chat_client
from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-word-prompt-parity-20261208')
PARAGRAPH = 'Real second paragraph'
STEPS = {'corrupt', 'count', 'document', 'free-text', 'audio', 'continuation'}


def read(name):
    return json.loads((EVIDENCE / name).read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


class WordAudioQualification(unittest.TestCase):
    def test_installed_services_returned_the_independently_sealed_payloads(self):
        packages = read('packages.json')['packages']
        managed = read('managed.json')
        self.assertEqual((managed['model_starts'], managed['client_requests'], managed['chat_requests']), (2, 12, 4))
        self.assertTrue(managed['monitor_reaped'])
        self.assertEqual(managed['physical_revision'], 710)
        archive = (EVIDENCE / 'managed-wires.json.gz').read_bytes()
        self.assertEqual(sha(archive), managed['wire_archive_sha256'])
        wires = json.loads(gzip.decompress(archive))
        self.assertEqual(set(packages), {'primary', 'fallback'})
        self.assertEqual(len({p['binary'] for p in packages.values()}), 2)
        self.assertEqual(len({p['model_pid'] for p in managed['packages'].values()}), 2)
        for role, sealed in packages.items():
            with self.subTest(role=role):
                row = managed['packages'][role]
                self.assertEqual((row['package'], row['engine']), (sealed['manifest_sha256'], sealed['binary']))
                self.assertEqual(len(sealed['negative_controls']), 26)
                self.assertEqual(len(sealed['client_files']), 10)
                self.assertEqual(row['model_generation'], 1)
                self.assertTrue(row['normal_stop'] and row['ports_free'] and row['no_remaining_children'])
                self.assertEqual(set(row['responses']), STEPS)
                for name, response in row['responses'].items():
                    data = base64.b64decode(wires[role + '/' + name], validate=True)
                    self.assertEqual((sha(data), len(data)), (response['sha256'], response['bytes']))
                outcomes = row['outcomes']
                self.assertEqual((outcomes['input_tokens_count'], outcomes['input_tokens_used']), (421, 421))
                self.assertEqual(outcomes['paragraph'], outcomes['free_text'])
                self.assertEqual((outcomes['transcript'], outcomes['continuation']), (PARAGRAPH, PARAGRAPH))
                audio = base64.b64decode(wires[role + '/audio'], validate=True)
                reader = {'wav': chat_client.read_json, 'pcm16': chat_client.read_sse}[outcomes['audio_format']]
                history = chat_client.append_final([], reader(io.BytesIO(audio)))
                self.assertEqual(row['continuation_messages'][:1], history)
                self.assertNotIn(PARAGRAPH, row['continuation_messages'][1]['content'])

    def test_observation_binds_program_capacity_and_continuation(self):
        measured = read('profile-observations.json')
        lineage = read('candidate-lineage.json')
        for track, program, record, parent in (
            ('candidate', 'primary', live.WORD_AUDIO_PRIMARY_RECORD, live.CHATKIT_SCOPE_PRIMARY_RECORD),
            ('retained', 'fallback', live.WORD_AUDIO_RETAINED_RECORD, live.CHATKIT_SCOPE_RETAINED_RECORD),
        ):
            receipt, hashes, accepted, predecessor, _, _ = live.WORD_AUDIO_PREDECESSORS[record]
            self.assertEqual(predecessor, parent)
            self.assertEqual(accepted, measured[track]['acceptance_sha256'])
            result = read(program + '-business.json')
            self.assertEqual(result['binary'], lineage[program]['native_binary'])
            self.assertEqual(result['protocol'], lineage[program]['protocol'])
            self.assertEqual(set(measured[track]['roles']), {'primary', 'light'})
            for role, obs in measured[track]['roles'].items():
                with self.subTest(program=program, capacity=role):
                    self.assertEqual(hashes[role], ledger.digest(obs))
                    self.assertEqual(obs['engine'], result['binary'])
                    self.assertEqual(obs['protocol'], result['protocol'])
                    value = dict(format=record, profile=role,
                        identity=dict(binary_sha256=obs['engine'], protocol_sha256=obs['protocol']),
                        environment=dict(lease_result_sha256=obs['lease_sha256']),
                        business={'live': dict(observation=obs, acceptance_sha256=accepted,
                                               evidence_sha256={receipt: hashes[role]})})
                    self.assertEqual(live.word_audio_witness(value), obs)
                    for field, bad in (('counted', 485), ('continued_answer', ''),
                                       ('history_fields', ['id', 'transcript'])):
                        changed = copy.deepcopy(value)
                        changed['business']['live']['observation']['customer'][field] = bad
                        with self.assertRaises(ValueError):
                            live.word_audio_witness(changed)
                    with self.assertRaises(ValueError):
                        live.word_audio_witness(dict(value, profile='light' if role == 'primary' else 'primary'))

    def test_real_requests_and_returned_bytes(self):
        histories = read('continuation-messages.json')
        for program in ('primary', 'fallback'):
            result = read(program + '-business.json')
            archive = (EVIDENCE / (program + '-wires.json.gz')).read_bytes()
            self.assertEqual(sha(archive), result['wire_archive_sha256'])
            wires = json.loads(gzip.decompress(archive))
            self.assertEqual(len(wires), 12)
            self.assertEqual((result['status'], result['strict_status']), ('PASS', 'COMPLETED'))
            self.assertEqual((result['starts'], result['sdk_responses'], result['extra_diagnostics']), (2, 12, 0))
            for capacity, row in result['capacities'].items():
                with self.subTest(program=program, capacity=capacity):
                    self.assertEqual(set(row['received']), STEPS)
                    self.assertEqual(row['errors'], {})
                    self.assertEqual(row['model_exit'], 0)
                    raw = {}
                    for step, receipt in row['received'].items():
                        data = base64.b64decode(wires[capacity + '/' + step], validate=True)
                        self.assertEqual((len(data), sha(data)), (receipt['bytes'], receipt['sha256']))
                        raw[step] = data
                    self.assertEqual(json.loads(raw['corrupt'])['error']['code'], 'invalid_file_document')
                    document = json.loads(raw['document'])
                    self.assertEqual(json.loads(raw['count'])['input_tokens'], 421)
                    self.assertEqual(document['usage']['input_tokens'], 421)
                    structured = json.loads(document['output'][0]['content'][0]['text'])
                    self.assertEqual(structured, {'paragraph': PARAGRAPH})
                    self.assertEqual(json.loads(raw['free-text'])['output'][0]['content'][0]['text'], PARAGRAPH)
                    outcome = row['outcomes']
                    read_audio = {'wav': chat_client.read_json, 'pcm16': chat_client.read_sse}
                    completion = read_audio[outcome['audio_format']](io.BytesIO(raw['audio']))
                    self.assertEqual(completion.finish_reason, 'stop')
                    self.assertGreater(completion.usage['completion_tokens_details']['audio_tokens'], 0)
                    audio = completion.message['audio']
                    self.assertEqual(audio['transcript'], PARAGRAPH)
                    waveform = base64.b64decode(audio['data'], validate=True)
                    if outcome['audio_format'] == 'wav':
                        with wave.open(io.BytesIO(waveform)) as wav:
                            self.assertEqual((wav.getframerate(), wav.getsampwidth(), wav.getnchannels()), (24000, 2, 1))
                            self.assertGreater(wav.getnframes(), 0)
                    else:
                        self.assertEqual(len(waveform) % 2, 0)
                    self.assertGreater(len(waveform), 1024)
                    self.assertEqual((sha(waveform), len(waveform)), (outcome['audio_sha256'], outcome['audio_bytes']))
                    history = histories[program + '/' + capacity]
                    self.assertEqual(history['request_sha256'], row['received']['continuation']['request_sha256'])
                    self.assertEqual(history['messages'], [
                        {'role': 'assistant', 'content': None, 'audio': {'id': audio['id']}},
                        {'role': 'user', 'content': 'Repeat the previous assistant sentence exactly, without adding words.'},
                    ])
                    answer = json.loads(raw['continuation'])['choices'][0]
                    self.assertEqual((answer['finish_reason'], answer['message']['content']), ('stop', PARAGRAPH))


if __name__ == '__main__':
    unittest.main()
