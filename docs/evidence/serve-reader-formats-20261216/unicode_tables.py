"""Generate compact Unicode property tests not provided by Python unicodedata."""
import itertools
from pathlib import Path
import unicodedata
import sys


def points(source, *keys):
    text = (Path(sys.argv[1])/(source+'.txt')).read_text()
    assert '15.1.0' in text.splitlines()[0]
    result = set()
    for line in text.splitlines():
        row = line.split('#',1)[0]
        if not row.strip():
            continue
        nums, key = map(str.strip,row.split(';',1))
        if key in keys:
            pair = nums.split('..')
            result.update(range(int(pair[0],16),int(pair[-1],16)+1))
    return result


def emit(name, codes):
    def code(n):
        return r'\u%04x'%n if n<=65535 else r'\U%08x'%n
    s = '['
    for _, group in itertools.groupby(enumerate(sorted(codes)), lambda p:p[1]-p[0]):
        ls = [x[1] for x in group]
        token = code(ls[0]) if len(ls)==1 else code(ls[0])+'-'+code(ls[-1])
        if len(s.splitlines()[-1])+len(token)>90:
            s += '"\n    r"'
        s += token
    print(name+' = re.compile(\n    r"'+s+']")')


join = 'extracted/DerivedJoiningType'
print('# Unicode 15.1.0, Scripts, DerivedJoiningType, DerivedCoreProperties and')
print('# HangulSyllableType. Only needed for ASCII punycode labels (RFC 5892).')
print(Path(sys.argv[2]).read_text().rstrip())
emit('_JOIN_LEFT',points(join,'D','L'))
emit('_JOIN_RIGHT',points(join,'D','R'))
emit('_GREEK',points('Scripts','Greek'))
emit('_HEBREW',points('Scripts','Hebrew'))
emit('_KANA_HAN',points('Scripts','Hiragana','Katakana','Han'))
emit('_DISALLOWED',points('DerivedCoreProperties','Default_Ignorable_Code_Point') |
     points('HangulSyllableType','L','V','T') | set(range(0x20d0,0x2100)) | set(range(0x1d100,0x1d250)) |
     set(map(ord,'\u0640\u07fa\u302e\u302f\u3031\u3032\u3033\u3034\u3035\u303b')))
