"""Verify the client file list and the scoped client observations."""
from pathlib import Path
import runpy

root = Path(__file__).resolve().parent
verify = runpy.run_path(str(root.parent / 'serve-client-dependencies-20261228/verify.py'))
verify['delivery'](root, 'followup')
