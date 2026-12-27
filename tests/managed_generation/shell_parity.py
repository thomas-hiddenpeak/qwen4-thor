"""Compare real isolated workers. Use only a trusted, pinned previous build."""

import base64
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from shell_contract import digest, file, request, run

GROUPS = {
    "utility": [
        "sed -n '1h;2g;2p' input.txt",
        "sed -n '1~2p' input.txt",
        "printf 'a 2\\nb 1\\n'|sort -k2,2 -k1,1",
        "for i in {1..64};do echo 012345678901234567890;done >big;ls -lh",
        "printf 's/a/z/g\\n' > script; sed -f script -e 's/z/P/g' input.txt",
        "sed -n '1h;2H;3g;3p' input.txt",
        "sed -n '1h;2G;2p' input.txt",
        "sed -n '1h;2x;2p;3x;3p' input.txt",
        "sed 'n;s/c/C/' input.txt",
        "sed 'N;s/\\n/ /' input.txt",
        "sed 'y/abc/ABC/' input.txt",
        "sed -n '=' input.txt",
        "sed -n 'l' input.txt",
        "sed -n '1b end; p; :end' input.txt",
        "sed -n 's/a/z/; t end; p; :end' input.txt",
        "sed -n 's/a/z/; T end; p; :end' input.txt",
        "sed '2Q' input.txt",
        "sed '2q' input.txt",
        "sed -n 'N;P;D' input.txt",
        "printf 'b 2\\nc 1\\na 2\\n'|sort -k2,2n -k1,1r",
        "sed '1,2c changed' input.txt",
        "sed 's/a/A/2' input.txt",
        "printf 'abcabc\\n'|sed 's/a/A/2'",
        "sed -n '1p;3p' input.txt",
        "sed -n '$p' input.txt",
        "sed '1a ADD' input.txt",
        "sed -n '1h; 2H; 3g; 3p' input.txt",
    ],
    "composition": [
        'set -eu; echo "$unassigned"; echo tail',
        'set -u;echo "${never:-ok}";echo "$never";echo end',
        "set -e; false || echo keep; echo done",
        "set -e; if false; then echo bad;fi; echo good",
        'set -- a b; echo "${1-ok} ${2-no} ${#@}"',
        'x=hi; x+=there; echo "$x"',
        'a=(A B);a[1]=C; echo "${a[@]}"',
        "a=(x y);a+=(z);printf '%s\\n' \"${a[@]}\"",
        'a=(A B);unset a[1];echo "${a[@]}"',
        'name=ok;f() { local name=hi;echo "$name"; }; f;echo "$name"',
        'f() { echo inside; }; echo "$(f)"',
        "printf 'a\\nb\\n'|while read i;do echo \">>$i\";done",
        'for word in abc xyz; do case "$word" in a*) echo A;; *) echo X;; esac; done',
        "printf '%s\\n' 1 2 3|grep -E '[[:digit:]]+'",
        "printf '%s\\n' \"á 1\" \"É 2\"| grep -Eo '\\p{L}+'",
        "printf 'xc\\n'|sed -E 's/(.)c/[\\1]/g'",
        "printf 'ab\\nac\\n'|sed -n 's/a/x/p'",
        "cat /tmp/missing 2>/dev/null;echo status=$?",
        "printf \"ok\\n\" | sed -n '1p;2p'",
        "printf 'foo\\nbar\\n' | grep -v -e foo -e baz",
        "printf 'foo\\nbar\\n' | grep -Ec 'foo|bar'",
        "printf '%s\\n' a b a |sort | uniq -c",
        "printf 'a,b,c\\n'|cut -d, -f2-",
        "printf '%s\\n' {3..1}",
        "printf '%s\\n' {a..c}",
        "echo hi >'a b'; cat 'a b'",
        'x=one;echo "${x:+yes} ${y:=abc} $y"',
        "if [[ 'AB12' =~ ([A-Z]+)([0-9]+) ]]; then echo \"${BASH_REMATCH[1]}:${BASH_REMATCH[2]}\"; fi",
        "set -o pipefail;false|true;echo $?",
        "printf '%s\\n' foo | grep -q foo && echo yes",
    ],
    "language": [
        ". missing",
        ":; true;false; echo $?",
        'alias hi="echo hi";alias;alias hi; unalias hi;alias',
        "bg",
        "builtin echo works",
        "builtin foo",
        "caller",
        "command echo yes; command cat input.txt",
        "command -v cat echo test abc",
        "compgen -A builtin | sort",
        "compgen -A variable | sort",
        "compgen -c c",
        "complete",
        "compopt",
        "declare -i x=2+3; echo $x; declare -p x",
        "declare x=hey;declare -p x",
        "dirs;pushd /tmp;pwd;dirs;popd;pwd",
        "disown",
        "enable -n echo;echo A;enable echo;echo B",
        "eval 'echo hi'",
        "exec echo hi;echo after",
        "export X=ok; echo $X;unset X;echo done",
        "fc",
        "fg",
        'getopts a opt -a;echo "$opt $OPTIND"',
        "hash -r;hash",
        "history",
        "jobs",
        "kill 123",
        "let a=1+2;echo $a",
        'local x=abc;echo "$x"',
        "logout",
        'mapfile -t a <input.txt;echo "${a[0]} ${#a[@]} ${a[@]}"',
        "popd",
        "pushd",
        'read x y <input.txt;echo "$x:$y"',
        'readarray -t z <input.txt; printf "%s\\n" "${z[@]}"',
        'readonly x=foo; x=y;echo "$x"',
        "return 2;echo ok",
        'set -- one two three;shift;printf \'%s %s %s\\n\' "$#" "$1" "$2"',
        "set -o | head -3",
        "shopt -s nullglob; echo *.zz",
        "source input.txt",
        "suspend",
        "times",
        "trap 'echo done' EXIT;echo hello",
        "type -t cat;type -t printf;type bad",
        'typeset x=4;echo "$x"',
        "ulimit -n;ulimit -a|head -2",
        "umask;umask 077;umask",
        "unalias fake",
        "wait;echo $?",
        "function f { echo hello;return 2;echo bye; };f;echo $?",
        "f() { echo hi;return 4;echo bad; };f;echo $?",
        'f() { local name=inner;echo "$name"; };name=outer;f;echo "$name"',
        'let x=4; ((x++));echo "$x"',
        'for ((i=0;i<3;i++)); do echo "$i";done',
        'a=(one two);echo "${a[1]}"',
        "echo $((1+2*3)); echo $((2**3))",
        'echo "$BASH_VERSION $0 $USER $PATH $PWD $OLDPWD $HOME $IFS"',
        "type -a echo",
        "printf 'echo from_file\\n' > cmd;. cmd",
        "eval 'for i in a b;do echo \"$i\";done'",
        'read -r a b <<< "hello world";echo "$a:$b"',
        'for f in *.txt;do echo "${f%.txt}"; done',
        'echo "${x:-default}";s=abcdef;echo "${s:1:3} ${s^^} ${s/ab/EF}"',
        "[[ abc =~ ^a ]] && echo ok",
        'echo foo | read a;echo "$a"',
        'printf "%s\\n" {1..3}',
        "echo $(( 3 > 2 ))",
    ],
    "scope": [
        "compgen -A command | head -4",
        'compgen -W "abc abd b" a',
        "compgen -A file",
        "compgen -A directory",
        'complete -W "aa bb" thing;complete -p thing',
        "type -t wait;type -t notthere",
        "type -a cat",
        "type echo;type cd",
        "type -t kill;type -t alias;type -t test",
        'echo "$BASHOPTS";echo "$SHELLOPTS";echo "$HOSTTYPE $OSTYPE $MACHTYPE $HOSTNAME"',
        'echo "$PWD $OLDPWD"',
        "set -o",
        "set -o pipefail;false|true;echo $?",
        'set -- foo bar;echo "$@";shift;echo "$*"',
        "shopt -q nullglob;echo $?;shopt -s nullglob; shopt -q nullglob;echo $?",
        "hash echo;hash -t echo",
        "hash cat;hash -t cat",
        "hash foo",
        "dirs -v",
        "pwd;cd /tmp;cd -",
        "export X=foo; declare -p X",
        'f() { echo "$1";return 3; }; f value;echo $?',
        "readonly x=hello; readonly -p",
        "read -r key value <<< 'x y z';echo \"$key:$value\"",
        'IFS=, read -r a b <input.txt;echo "$a / $b"',
        'read -a row <<< "q w";echo "${row[1]}"',
        'unset a; echo "${a-unset}"',
        'let "x=5*2"; let x++;echo $x',
        'a=3; let "a += 2"; echo "$a"',
        "true && echo yes || echo fail",
        'echo "$((3<2)) $((1==1)) $((1<<4))"',
        "echo x{a,b}y",
        "echo $((4/0))",
        "cat <<< foo",
        'echo "${a:-${b:-hi}}"',
        'a=xxABCxx; echo "${a#xx} ${a##x*} ${a%xx} ${a//x/X}"',
        "printf 'echo hi\\nreturn 4\\necho bye\\n' >f;source f; echo $?",
        "eval 'f() { echo yep; }';f",
        'for i in a b;do echo "$i";done',
        "false;wait;echo $?",
        "bind",
        "help type",
        "help echo",
        "help -s echo",
    ],
    "introspection": [
        "type -t source;type -t wait;type -t printf;type -t run",
        'command -v cat echo true false cd shopt unknown;echo "$?"',
        "type -t bind;type -t logout;type -t help;type -t do",
        "compgen -A command",
        "compgen -A builtin",
        "compgen -A variable",
        "compgen -b e",
        "compgen -c c",
        'compgen -W "alpha beta" z',
        "compgen -f",
        "dirs -p",
        "complete -p",
        "wait 1",
        "hash",
        "help unknown",
        "help -s",
        "help -s type",
        'echo "$BASH_VERSION $SHLVL $OPTIND $PWD $HOSTNAME $OSTYPE $HOSTTYPE $MACHTYPE"',
        'ls /mnt/data; set -- aaa bbb; echo "$@" "$#" "$0"',
        'shopt -s expand_aliases; alias ll="ls";ll',
        "set -o noclobber; echo a>f;echo b>f;cat f",
        "printf 'k1\\nk2\\n' | sed -n '1,2p'",
        "grep -n -B1 c input.txt",
        "grep -l -r a .",
        "wc input.txt input.txt",
        "wc -cw input.txt input.txt",
        "cat -n input.txt",
        "ls -lh",
    ],
    "filters": [
        "cat -A input.txt",
        "cat -s input.txt",
        "cat -T input.txt",
        "cat --number input.txt",
        "cat --show-ends input.txt",
        "head --lines=2 input.txt",
        "head -q -n1 input.txt",
        "head -v -n1 input.txt",
        "head -1 input.txt input.txt",
        "tail --lines 1 input.txt",
        "tail -c +2 input.txt",
        "wc -L input.txt",
        "wc --chars input.txt",
        "wc -l input.txt input.txt",
        "ls -A",
        "ls -1",
        "ls -d /mnt/data",
        "ls -R .",
        "ls -h",
        "mkdir -p /tmp/q;pushd /tmp/q;popd",
        "sort -u input.txt",
        "sort -s -k1,1 input.txt",
        "sort -o sorted input.txt;cat sorted",
        "sort --ignore-case input.txt",
        "uniq -s 2 input.txt",
        "uniq -c input.txt",
        "cut --delimiter=, --fields=1 input.txt",
        "tr '[:lower:]' '[:upper:]' < input.txt",
        "grep -A1 a input.txt",
        "grep -B1 c input.txt",
        "grep -C1 c input.txt",
        "grep -m 1 a input.txt",
        "grep -H a input.txt",
        "grep -r a .",
        "grep -l a input.txt",
        "grep -L z input.txt",
        "grep -P 'a' input.txt",
        "grep -f input.txt input.txt",
        "grep -Eo 'a|a,b' input.txt",
        "grep -Eo '(a|a,b)' input.txt",
        "grep -o 'a\\|b' input.txt",
        "grep 'a|b' input.txt",
        "grep 'a\\+' input.txt",
        "grep -E 'a+' input.txt",
        "grep '\\w' input.txt",
        "grep -E '[[:alpha:]]+' input.txt",
        "printf 'hello 123\\n' | grep -o '\\d\\+'",
        "printf 'hello 123\\n' | grep -oE '\\d+'",
        "printf '你好123\\n' | grep -oE '.'",
        "printf 'ab ab\\n' | sed 's/\\(a\\)b/\\1x/g'",
        "printf 'ab ab\\n' | sed -E 's/(a|ab)/X/g'",
        "printf 'ab ab\\n' | sed -E 's/(a)(b)/\\2\\1/g'",
        "sed 's/+/B/g;s/c/C/' input.txt",
        "sed 's/a/z/g;s/z/P/' input.txt",
        "sed '2,$d' input.txt",
        "sed '/a/!d' input.txt",
        "sed -n '/a/p' input.txt",
        "sed '1a test' input.txt",
        "sed '2i test' input.txt",
        "sed '2c test' input.txt",
        "sed -e 2d -e 's/b/B/' input.txt",
        "printf 'Hello 世界\\n'|grep -io 'hello'",
        "grep -E '(' input.txt",
        "grep -E '(?=a)' input.txt",
        "printf 'ab\\nab\\n' | grep -E '(a)\\1'",
        "printf 'aaab\\n' |grep -oE 'a+?'",
        "printf 'a.b\\nacb\\n'|grep -F a.b",
        "printf 'abc\\n'|grep -w b",
        "printf 'é\\nÉ\\n'|grep -i é",
    ],
    "options": [
        "basename -a a/b c/d",
        "basename -s .txt a/b.txt c/d.txt",
        "basename --multiple a/b c/d",
        "basename --suffix=.txt a/b.txt c/d.txt",
        "printf -v answer 'hi %s' there; echo \"$answer\"",
        "printf 'a\\tb\\n'|cat -et",
        "cat -u input.txt",
        "printf 'ab\\n\\n\\ncc\\n' | cat -bns",
        "printf 'x\\n' > other; ls -S",
        "printf 'x\\n' > other; ls -t",
        "mv -v input.txt renamed",
        "grep --include='*.txt' -r a .",
        "grep --exclude='*.txt' -r a .",
        "mkdir -p foo;echo a >foo/skip;grep -r --exclude-dir=foo a .",
        "grep -n -C1 b input.txt",
        "grep --max-count=1 a input.txt",
        "grep --after-context=1 c input.txt",
        "grep --before-context=1 c input.txt",
        "grep --context=1 c input.txt",
        "grep --files-with-matches a input.txt",
        "printf 's/a/b/g\\n' > script;sed -f script input.txt",
        "printf 's/a/b/g\\n' > script;sed -i -f script input.txt;cat input.txt",
        "printf 'x2\\nx10\\nx1\\n'|sort -V",
        "printf '1M\\n2K\\n50\\n'|sort -h",
        "printf 'FEB\\nJAN\\nAPR\\n' |sort -M",
        "printf 'x\\n z\\na\\n'|sort -b",
        "printf 'x\\n-a\\na\\n'|sort -d",
        "sort -c input.txt",
        "printf 'a\\nb\\n'|sort -c; echo $?",
        "printf 'xaa\\naab\\n'|sort -k1.3",
        "printf 'z 2\\na 1\\ny 2\\n'|sort -k2,2n",
        "printf 'z 2\\na 1\\ny 2\\n'|sort -s -k2,2n",
        "printf 'z 2\\na 1\\ny 2\\n'|sort -u -k2,2n",
        "printf 'z\\na\\n' >extra;sort input.txt extra",
        "uniq input.txt report;cat report",
        "printf '22\\n11\\n'|sort --numeric-sort",
        "printf 'a\\nb\\nc\\n'|tail -n +2",
        "printf '1\\t2\\n'|cut -f2",
        "printf 'a\\tb\\n' | cat -A",
        "printf 'x\\n'|tee -a file;cat file",
        "ls --almost-all",
        "ls --directory .",
        "ls --classify",
        "ls --reverse",
        "printf 'z\\na\\n'|sort --reverse",
        "printf 'abc\\n'|tr --delete b",
        "printf 'a\\na\\nb\\n'|uniq --count",
        "printf 'a\\na\\nb\\n'|uniq --repeated",
        "printf 'a\\na\\nb\\n'|uniq --unique",
        "printf 'A\\na\\nb\\n'|uniq --ignore-case",
        "printf 'hi\\n'|head --bytes=2",
        "printf 'hi\\n'|tail --bytes=2",
        "printf 'a:b\\n'|cut -s -d: -f1",
    ],
}
PROGRAMS = [
    "basename",
    "cat",
    "cut",
    "dirname",
    "echo",
    "false",
    "grep",
    "head",
    "ls",
    "mkdir",
    "mv",
    "printf",
    "pwd",
    "rm",
    "sed",
    "sleep",
    "sort",
    "tail",
    "tee",
    "tr",
    "true",
    "uniq",
    "wc",
]


def compare(previous, candidate):
    sizes = {}
    for group, scripts in GROUPS.items():
        for i, script in enumerate(scripts):
            # File timestamps are generated in the worker at minute granularity.
            # Repeat this pair only when a minute boundary separates them.
            before = int(time.time() / 60)
            a = run(previous, request(script))
            b = run(candidate, request(script))
            if script.endswith("ls -lh") and int(time.time() / 60) != before:
                a = run(previous, request(script))
                b = run(candidate, request(script))
            if script == "help -s":
                heading = a["frames"][0]
                assert heading["stdout"].startswith("just-bash shell builtins\n")
                heading["stdout"] = heading["stdout"].replace(
                    "just-bash shell builtins\n", "q4t shell builtins\n", 1
                )
            assert a["rc"] == 0 and a == b, (
                group,
                i,
                script,
                str(a)[:250],
                str(b)[:250],
            )
        sizes[group] = len(scripts)
    index = run(previous, request("help"))["frames"][0]["stdout"]
    topics = sorted(index.split("\n\n")[1].split())
    assert len(set(topics)) == len(topics) == 59
    for scripts in [
        [f"help '{name}'" for name in topics],
        [f"{name} --help" for name in PROGRAMS],
    ]:
        for i in range(0, len(scripts), 25):
            chunk = scripts[i : i + 25]
            a, b = (run(engine, request(*chunk)) for engine in [previous, candidate])
            assert len(a["frames"]) == len(chunk) and a["rc"] == 0 and a == b, (
                chunk,
                [i for i, (x, y) in enumerate(zip(a["frames"], b["frames"])) if x != y],
            )
    license_text = run(candidate, request("help --license"))["frames"][0]["stdout"]
    assert (
        "Apache License" in license_text
        and "END OF TERMS AND CONDITIONS" in license_text
    )
    return dict(
        groups=sizes,
        help_topics=topics,
        programs=PROGRAMS,
        identity="help -s",
        license="Apache-2.0",
    )


ROUTES = [
    "source missing 2>diag",
    "builtin nonexistent 2>diag",
    "builtin nonexistent 2>/dev/null",
    "source missing 2>&1",
    "f() { source missing; }; f 2>diag",
    "source missing 2>diag; cat diag",
    "local x=abc 2>diag",
    "source missing 2>diag; echo end",
    "printf '%s' \"$(source missing)\" 2>diag",
    'f() { echo hi; };f "$(source missing)" 2>diag',
    'f() { read x; echo "$x"; }; f <input.txt; f <input.txt',
    'x=(public old); f() { local x=private; }; f; echo "$x / ${x[0]}"',
    'f() { local -i n=1; }; f; n=abc;echo "$n"',
    'f() { local -r x=private;return 2; }; f; x=y;echo "$x"',
    "printf 'read x;echo \"$x\"\\n' >load;source load <input.txt;source load <input.txt",
    "eval 'read x;echo \"$x\"' <input.txt;eval 'read x;echo \"$x\"' <input.txt",
    '{ read x; { read y; echo "$y"; } >file;read z;echo "$x:$z"; } <input.txt;cat file',
]


def routes(previous, candidate):
    # Check public output, private bytes and terminal frames, including
    # deliberate corrections to the reference worker in both modes.
    same = 0
    corrected = []
    error = "bash: missing: No such file or directory\n"
    for stream in (False, True):
        for i, script in enumerate(ROUTES):
            a, b = (
                run(exe, request(script, stream=stream))
                for exe in (previous, candidate)
            )
            assert a["rc"] == b["rc"] == 0
            if i not in (8, 9, 14):
                assert a == b, (stream, script, a, b)
                same += 1
                continue
            if i == 14:
                assert a["frames"][-1]["stdout"] == "\n\n"
                parts = ["a,b\n", "a,b\n"]
                expected = dict(
                    path="/mnt/data/load",
                    data=base64.b64encode(b'read x;echo "$x"\n').decode(),
                )
            else:
                assert a["frames"][-1]["stderr"] == (error if i == 8 else "")
                assert a["result"] == dict(files=[dict(path="/mnt/data/diag", data="")])
                parts = [] if i == 8 else ["hi\n"]
                expected = dict(
                    path="/mnt/data/diag",
                    data=base64.b64encode(error.encode()).decode(),
                )
            frames = (
                [dict(index=0, stdout=part, stderr="") for part in parts]
                if stream
                else []
            )
            frames.append(
                dict(
                    stdout="".join(parts),
                    stderr="",
                    outcome=dict(type="exit", exit_code=0),
                )
            )
            assert b["frames"] == frames and b["result"] == dict(files=[expected])
            corrected.append(
                ("stream" if stream else "final")
                + "/"
                + {8: "private_diagnostic", 9: "nested_diagnostic", 14: "source_input"}[
                    i
                ]
            )
    # A branch back to a label must not evade the action work budget.
    row = run(candidate, request("echo staged > file; sed ':again;b again' input.txt"))
    assert row == dict(rc=4, result=None, frames=[]), row
    return dict(same=same, corrected=corrected, loop_denied=True)


def pressure(candidate):
    checks = []
    for name, mb, script, expected in [
        ("file", 8, "wc -c input.txt", "8388608 input.txt\n"),
        (
            "two_files",
            8,
            "wc -c input.txt;wc -c second.txt",
            "8388608 input.txt\n8388608 second.txt\n",
        ),
        (
            "reuse",
            6,
            "for i in {1..8};do mapfile -t a < input.txt; unset a; done;echo ok",
            "ok\n",
        ),
        (
            "over_budget",
            6,
            "echo dirty > staged; mapfile -t a < input.txt;mapfile -t b < input.txt;mapfile -t c < input.txt;mapfile -t d < input.txt;echo bad",
            None,
        ),
        ("new_worker", 0, "echo fresh", "fresh\n"),
    ]:
        req = request(script)
        data = (b"x" * ((1 << 17) - 1) + b"\n") * mb * 8
        req["files"] = [file("/mnt/data/input.txt", data)]
        if name == "two_files":
            req["files"].append(file("/mnt/data/second.txt", data))
        row = run(candidate, req)
        if expected is None:
            assert row == dict(rc=4, frames=[], result=None), (name, str(row)[:300])
        else:
            assert row == dict(
                rc=0,
                frames=[
                    dict(
                        stdout=expected,
                        stderr="",
                        outcome=dict(type="exit", exit_code=0),
                    )
                ],
                result=dict(files=[]),
            ), (name, str(row)[:300])
        checks.append(name)
    return checks


if __name__ == "__main__":
    if not __debug__ or not os.geteuid():
        raise SystemExit("unprivileged user with assertions required")
    old, new, path = map(Path, sys.argv[1:])
    asset = old.parent / "hosted-shell/shell.js"
    assert (
        digest(asset)
        == Path("src/server/contracts/shell_workspace.sha256").read_text().strip()
    )
    assert not (new.parent / "hosted-shell").exists()
    results = dict(
        previous=digest(old),
        engine=digest(new),
        asset=digest(asset),
        pressure=pressure(new),
        routes=routes(old, new),
        **compare(old, new),
    )
    path.write_text(json.dumps(results, indent=2) + "\n")
    print(results["groups"], results["pressure"])
