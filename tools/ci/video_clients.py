"""Run the affected Python SDK replay with existing pins or isolated CI environments."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
REPLAY = ROOT / 'docs/evidence/serve-video-software-codecs-20261211/verify_python.py'


def run(plan):
    subprocess.run([sys.executable, '-IB', REPLAY, '--sdk-plan', plan], cwd=ROOT, check=True)


if __name__ == '__main__':
    if os.environ.get('Q4T_SDK_PLAN'):
        run(Path(os.environ['Q4T_SDK_PLAN']).resolve(strict=True))
    else:
        build = ROOT / 'build'
        build.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=build) as tmp:
            paths = {}
            for version in ('2.8.1', '2.33.0', '3.42.1', '3.55.1'):
                env = Path(tmp) / version
                subprocess.run([sys.executable, '-m', 'venv', env], check=True)
                python = env / 'bin/python'
                subprocess.run([python, '-m', 'pip', 'install', '--disable-pip-version-check',
                                '--only-binary=:all:', f'openai=={version}'], check=True)
                paths['python-' + version] = str(python)
            plan = Path(tmp) / 'sdk-plan.json'
            plan.write_text(json.dumps({'sdks': paths}))
            run(plan)
