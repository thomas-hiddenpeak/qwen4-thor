"""Replay keyed history with a verified standalone package and local SDKs."""
import gzip
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent


def replay(sdk, work, side):
    history = HERE.parent/'serve-history-content-parts-20261221'
    collect = runpy.run_path(str(HERE.parent/'serve-message-append-history-20261220/verify.py'))['collect']
    cases = runpy.run_path(str(history/'cases.py'))['keyed']()
    pin = {'audit':HERE.parent/'serve-search-raw-answer-20261222/readback.json',
           'old':HERE.parent/'serve-raw-positions-20261222/readback.json',
           'new':HERE/'readback-first.json','revised':HERE/'readback-second.json',
           'final':HERE/'readback.json'}[side]
    result = collect(work, json.loads(sdk.read_bytes()), cases, {side:json.loads(pin.read_bytes())})
    assert result[side] == json.loads(gzip.decompress((HERE/'audit.json.gz').read_bytes()))[side]
    print(side, sum(map(len,result[side].values())), 'matched')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    replay(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3])
