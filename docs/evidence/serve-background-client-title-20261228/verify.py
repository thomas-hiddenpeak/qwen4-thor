"""Check the matching reader release and prior project observations."""
from pathlib import Path
import runpy

root = Path(__file__).resolve().parent
verify = runpy.run_path(str(root.parent / 'serve-background-client-20261228/verify.py'))
clients = verify['clients']
verify['delivery'](root, 'serve-client-dependencies-title-20261228', clients.PROJECT_TITLE.files)
