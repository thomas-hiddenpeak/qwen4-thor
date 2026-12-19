"""Bind late header/geometry checks to their own host builds, separate from TLS."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from archive import read, write

if __name__ == '__main__':
    b, w = map(Path, sys.argv[1:])
    original = w / 'reviewed'
    source = b / 'identity/generated/q4t/server/chat_protocol_sources.json'
    write('expansion.json.gz', dict(before=read(w / 'geom-pre.json'), after=read(w / 'geom-post.json'),
                                    bounds=read(w / 'bounds-late.json'), history=read(w / 'history.json'),
                                    audit=read(b / 'final-audit.log'), native=read(b / 'native.json'),
                                    sources=source.read_text(), driver=(b / 'link.py').read_text(),
                                    probes=[read(p / 'probe-link.json') for p in [original, b]],
                                    units=read(b / 'units-link.json'), tests=(b / 'units.log').read_text(),
                                    limits=read(w / 'limits.json')))
