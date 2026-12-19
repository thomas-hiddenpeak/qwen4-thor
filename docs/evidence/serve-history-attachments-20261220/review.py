"""Archive the targeted post-review retest without altering the earlier evidence."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from archive import capture, read, write

if __name__ == '__main__':
    b, w = map(Path, sys.argv[1:])
    drivers = {k: (b / k).read_text().replace('/home/rm01/models/dev/qwen4-thor', '<registered-worktree>')
               for k in ['business.py', 'preflight.py', 'run.py', 'link.py']}
    write('review.json.gz', dict(before=read(w/'bounds-before.json'), after=read(w/'bounds-after.json'),
                                 history=read(w / 'history.json'), audit=read(b / 'final-audit.log'),
                                 drivers=drivers, device=capture('review', b, w)))
