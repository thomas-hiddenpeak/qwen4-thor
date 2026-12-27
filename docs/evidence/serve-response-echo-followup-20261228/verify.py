"""Check the shared readers and this delivery's independent project replay."""
from pathlib import Path
import runpy

assert __debug__
here = Path(__file__).resolve().parent
shared = runpy.run_path(str(here.parent/'serve-response-echo-20261228'/'verify.py'))
shared['delivery'](here, 'serve-response-local-target-package-20261223', shared['clients'].FOLLOWUP_FILES)
