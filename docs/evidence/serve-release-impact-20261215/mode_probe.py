"""Exercise the release reviewer on executable-bit changes only."""
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root))
from tools.ci import release_evidence
from tools.ci.test_release_evidence import EvidenceTests


def check(key):
    test = EvidenceTests()
    test.setUp()
    try:
        name = getattr(test, key)
        test.git('config', 'core.filemode', 'true')
        target = test.repo / name
        target.chmod(0o644)
        if test.git('ls-tree', test.base, '--', name).split()[0] != '100644':
            raise ValueError('fixture requires regular non-executable files')
        target.chmod(0o755)
        head = test.commit()
        old_blob, new_blob = (test.git('rev-parse', commit + ':' + name)
                              for commit in (test.base, head))
        assert old_blob == new_blob
        assert test.git('ls-tree', head, '--', name).split()[0] == '100755'
        report = release_evidence.review(test.repo, head)
        row = report['receipts'][test.first]
        return dict(same_blob=True, source_mode='100644', head_mode='100755',
                    inputs=row['changed_inputs'], artifacts=row['changed_artifacts'],
                    references=report['current_input_references'])
    finally:
        assert test.doCleanups()


print(json.dumps({key: check(key) for key in ('name', 'proof')}, indent=2))
