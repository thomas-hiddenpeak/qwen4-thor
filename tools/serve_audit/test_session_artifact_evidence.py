"""Prevent metadata, mutable sources or a different customer from standing in for a real output download."""
from collections import Counter
from copy import deepcopy
import json
import unittest

from .session_artifact_evidence import (PRODUCER, artifact_campaign, artifact_rows, historical_artifacts,
                                        produced_files, verify_cleanup)
from .sdk_business_evidence import CLIENTS, Catalog, EVIDENCE


class SessionArtifacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = EVIDENCE/'serve-session-artifact-sdk-20261130'
        cls.actors = json.loads((cls.directory/'issued-six-sdk-wire.json').read_bytes())
        cls.publication = json.loads((EVIDENCE/'serve-hosted-skill-archives-20261130/delivery.json').read_bytes())['publication']
        cls.producer = cls.actors[PRODUCER]['producer']
        cls.catalog = Catalog.published()
        cls.documents, cls.binary = produced_files(cls.producer, CLIENTS, cls.publication, cls.catalog)

    def validate(self, packets):
        sdk = CLIENTS[0]
        return artifact_rows(packets, sdk, self.actors[sdk]['resource'], self.producer['second'],
                             self.documents, self.binary, self.catalog)

    def test_each_sdk_reads_original_bytes_and_deletes_its_own_output(self):
        _, packets, statuses, source = artifact_campaign(self.directory, CLIENTS, self.catalog)
        self.assertEqual((source['revision'],len(packets),statuses['404']), (634,100,48))
        downloads = Counter(sdk for sdk,r in packets if r['status'] == 200 and r['mime'] == 'application/octet-stream')
        self.assertEqual(downloads, {sdk:1 for sdk in CLIENTS})
        old = historical_artifacts(self.directory, CLIENTS, self.catalog)
        self.assertEqual(len(old),84)
        self.assertTrue({r['trace'] for r in old}.isdisjoint(r['trace'] for _,r in packets))

    def test_matching_sdk_and_http_digests_cannot_qualify_different_source_bytes(self):
        packets = deepcopy(self.actors[CLIENTS[0]]['packets'])
        binary = dict(self.binary, sha256='0'*64)
        packets[2]['parsed'] = packets[2]['wire']['reply'] = binary
        with self.assertRaisesRegex(ValueError, 'source bytes'):
            self.validate(packets)

    def test_delete_must_preserve_every_sibling(self):
        packets = deepcopy(self.actors[CLIENTS[0]]['packets'])
        extra = self.actors[CLIENTS[0]]['resource']
        for value in (packets[-2]['parsed'], packets[-2]['wire']['reply']):
            value['data'].append(extra)
        with self.assertRaisesRegex(ValueError,'page'):
            self.validate(packets)

    def test_foreign_parent_and_peer_cannot_be_relabelled_as_missing(self):
        for index,change in ((8,{'path':self.actors[CLIENTS[0]]['packets'][2]['wire']['path']}),
                             (7,{'role':'owner'})):
            with self.subTest(index=index):
                packets = deepcopy(self.actors[CLIENTS[0]]['packets'])
                packets[index]['wire'].update(change)
                with self.assertRaisesRegex(ValueError,'tenant, parent'):
                    self.validate(packets)

    def test_callback_must_return_the_actual_record_on_the_same_call(self):
        for field,value in (('call_id','call_wrong'),('output','{"publication_revision":0}')):
            with self.subTest(field=field):
                producer=deepcopy(self.producer)
                row=next(r for r in producer['rows'] if r['status']==202)
                row['body']['events'][0][field]=value
                with self.assertRaisesRegex(ValueError,'request parameters'):
                    produced_files(producer,CLIENTS,self.publication,self.catalog)

    def test_deletion_of_workspace_source_cannot_pass_as_artifact_cleanup(self):
        from .agent_registry_business import projection
        cleanup=deepcopy(self.actors[PRODUCER]['cleanup'])
        row=cleanup['rows'][0]
        row['reply']['data'].pop()
        row['sdk_projection']=projection(row['reply'])
        with self.assertRaisesRegex(ValueError,'workspace sources'):
            verify_cleanup(cleanup,self.producer,self.documents,self.catalog)
