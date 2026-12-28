"""Check the shared readers and this delivery's independent project replay."""
from pathlib import Path
import runpy

assert __debug__
here = Path(__file__).resolve().parent
shared = runpy.run_path(str(here.parent/'serve-speech-contract-20261228'/'verify.py'))
shared['delivery'](here, 'serve-stream-options-title-20261228', shared['clients'].PROJECT_TITLE_FILES)
