"""Restore both rev416 qualification files and verify the original signed size and hash."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def verify():
    result = json.loads((HERE/'verification.json').read_bytes())
    historical = ROOT/'docs/evidence/serve-realtime-mcp-binding-delivery-20261120'
    accepted = json.loads((historical/'acceptance.json').read_bytes())
    build = ROOT/'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='mcp-historical-', dir=build) as temp:
        raw = subprocess.check_output([sys.executable, '-IB', historical/'reconstruct.py',
                                       '--output', Path(temp)/'restored'], cwd=ROOT, timeout=90)
        restored = json.loads(raw)
    assert restored['status'] == 'PASS_EXACT_PUBLIC_RECONSTRUCTION'
    assert set(restored['records']) == {'primary', 'light'}
    for role, record in restored['records'].items():
        expected = accepted['composed_qualification_files_retained_by_exact_sha256'][role]
        assert record == {key: expected[key] for key in ('sha256', 'bytes')}
    assert restored == result['restored']
    assert result['failure']['conclusion'] == 'failure' and result['failure']['errors'] == 2
    assert result['shipping_manager'] == result['failure']['head']
    assert set(result['sealed_candidate']) == {'primary','fallback'}
    print('Both rev416 qualification records restored at their original byte sizes and SHA-256.')


if __name__ == '__main__':
    verify()
