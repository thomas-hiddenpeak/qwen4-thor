"""Use the same pinned-revision TLS, quota, model and cleanup fixture as Responses audio."""
import argparse
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path
import sys

from acceptance import run
import reopen

previous = Path(__file__).resolve().parent.parent / 'serve-responses-audio-20261212'
sys.path.insert(0, str(previous))
spec = importlib.util.spec_from_file_location('thor_fixture', previous / 'device.py')
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)
driver.run = run
if __name__ == '__main__':
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--restore-from', type=Path)
    options, argv = parser.parse_known_args()
    if options.restore_from:
        prior = options.restore_from.resolve(strict=True)
        observed = json.loads((prior/'execution.json').read_bytes())
        assert observed['exit_code']==0 and observed['ports_free'] and observed['before']==observed['after']
        command = driver.package.command
        def restore(core, manifest, *, state_directory):
            engine = Path(argv[argv.index('--engine')+1]).resolve(strict=True)
            with engine.open('rb') as data:
                assert hashlib.file_digest(data,'sha256').hexdigest()==observed['engine']
            shutil.copytree(prior/'objects',state_directory.parent/'objects')
            return command(core,manifest,state_directory=state_directory)
        driver.package.command = restore
        driver.run = lambda *args: reopen.run(prior,*args)
    sys.argv[1:] = argv
    driver.main()
