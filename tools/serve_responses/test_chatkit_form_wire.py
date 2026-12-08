"""Check a real pending form and its submission across browser and management."""
import gzip
import hashlib
import json
from pathlib import Path
import unittest


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-chatkit-workflow-browser-20261208')


class ChatKitFormWire(unittest.TestCase):
    report_name = 'forms-light-observation.json'

    @classmethod
    def setUpClass(cls):
        report = json.loads((EVIDENCE / cls.report_name).read_bytes())
        light = report.get('light', report)
        packed = (EVIDENCE / light['recorded_archive']).read_bytes()
        if hashlib.sha256(packed).hexdigest() != light['wire_sha256']:
            raise ValueError('unexpected wire archive')
        cls.documents = json.loads(gzip.decompress(packed))
        cls.business = light['business']

    def captures(self, operation, mime):
        for call in self.business['calls']:
            name = call.get('file', '')
            if (name.startswith('form-wire/') and call.get('operation') == operation
                    and call['mime'] == mime):
                raw = self.documents[name]['body'].encode()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), call['sha256'])
                if mime == 'application/json':
                    yield json.loads(raw)['data']
                else:
                    yield [json.loads(line[6:]) for line in raw.splitlines()
                           if line.startswith(b'data: ')]

    def test_pending_and_answered_views_match_streams_and_pages(self):
        create, = self.captures('threads.create', 'text/event-stream')
        submit, = self.captures('threads.add_structured_input', 'text/event-stream')
        pages = list(self.captures('items.list', 'application/json'))
        self.assertEqual(len(pages), 2)
        item_id = self.business['form_id']
        views = []
        for page, events, kind in zip(pages, (create, submit),
                                      ('thread.item.done', 'thread.item.replaced')):
            item, = [row for row in page if row['id'] == item_id]
            streamed, = [event['item'] for event in events if event['type'] == kind
                         and event['item']['id'] == item_id]
            self.assertEqual(item, streamed)
            self.assertEqual(item['thread_id'], self.business['form_thread'])
            views.append(item)
        pending, answered = views
        self.assertEqual((pending['status'], answered['status']), ('pending', 'answered'))
        question, = pending['inputs']
        self.assertNotIn('description', question)
        self.assertNotIn('answer', question)
        value = self.business['submitted_value']
        self.assertEqual(answered['inputs'], [
            {**question, 'answer': {'values': [value], 'skipped': False}}])
        reply, = [event['item'] for event in submit if event['type'] == 'thread.item.done'
                  and event['item']['type'] == 'assistant_message']
        self.assertEqual(''.join(part['text'] for part in reply['content']), value)
        self.assertEqual(reply, next(row for row in pages[1] if row['id'] == reply['id']))

    def test_management_retains_call_identity_arguments_and_output(self):
        pages = list(self.captures(None, 'application/json'))
        self.assertEqual(len(pages), 2)
        before, after = (next(item for item in page if item['id'] == self.business['form_id'])
                         for page in pages)
        self.assertEqual(before['arguments'], after['arguments'])
        self.assertEqual(before['call_id'], after['call_id'])
        self.assertEqual(after['call_id'], self.business['form_call'])
        self.assertEqual((before['status'], after['status']), ('in_progress', 'completed'))
        self.assertIsNone(before['output'])
        completed = json.loads(after['output'])
        self.assertEqual(completed['status'], 'answered')
        question, = completed['inputs']
        self.assertEqual(question['answer'],
                         {'values': [self.business['submitted_value']], 'skipped': False})


class RollbackFormWire(ChatKitFormWire):
    report_name = 'forms-fallback-light.json'
