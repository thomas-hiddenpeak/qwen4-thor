"""Use the same pinned-revision TLS, quota, model and cleanup fixture as Responses audio."""
import importlib.util
from pathlib import Path
import sys

from acceptance import run

previous = Path(__file__).resolve().parent.parent / 'serve-responses-audio-20261212'
sys.path.insert(0, str(previous))
spec = importlib.util.spec_from_file_location('thor_fixture', previous / 'device.py')
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)
driver.run = run
if __name__ == '__main__':
    driver.main()
