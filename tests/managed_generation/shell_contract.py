"""Exercise the shell worker protocol with private, synthetic data."""

import base64
import hashlib
import json
import os
import select
import signal
import socket
import struct
import sys
from pathlib import Path


def run(exe, req, *, cancel=False):
    data = json.dumps(req, ensure_ascii=False).encode()
    r, w = socket.socketpair()
    with r, w:
        r.settimeout(15)
        child = os.posix_spawn(
            exe,
            [str(exe), "--hosted-shell-worker", str(os.getpid()), str(1 << 30)],
            {"PATH": "/nonexistent"},
            file_actions=[(os.POSIX_SPAWN_DUP2, w.fileno(), 3)],
        )
        w.close()
        frames = []

        def read(n):
            out = bytearray()
            while len(out) < n:
                x = r.recv(n - len(out))
                if not x:
                    raise EOFError()
                out.extend(x)
            return out

        try:
            r.sendall(struct.pack("=Q", len(data)) + data)
            while size := struct.unpack("=I", read(4))[0]:
                assert size <= 1 << 20 and len(frames) < 513
                v = json.loads(read(size))
                frames.append(v)
                if v.get("type") == "resource_read":
                    text = b"revision=42"
                    r.sendall(struct.pack("=I", len(text)) + text)
                else:
                    r.sendall(b"\0" if cancel else b"\1")
            out = bytearray()
            while part := r.recv(65536):
                out.extend(part)
                assert len(out) <= 32 << 20
            result = json.loads(out)
        except (EOFError, ConnectionResetError):
            result = None
        except BaseException:
            os.kill(child, signal.SIGKILL)
            raise
        finally:
            fd = os.pidfd_open(child)
            try:
                if not select.select([fd], [], [], 2)[0]:
                    os.kill(child, signal.SIGKILL)
            finally:
                os.close(fd)
            _, status = os.waitpid(child, 0)
    return dict(rc=os.waitstatus_to_exitcode(status), frames=frames, result=result)


def file(name, data=b"42", writable=True):
    return dict(path=name, data=base64.b64encode(data).decode(), writable=writable)


def request(*commands, **kw):
    return dict(
        commands=commands,
        files=[
            file("/mnt/data/input.txt", b"a,b\nc,d\na,b\n"),
            file("/mnt/skills/foo/SKILL.md", writable=False),
        ],
        output_characters=65536,
        **kw,
    )


def cases():
    for name, script in {
        "cwd": 'pwd; echo "$HOME $PATH $PWD"; ls -a',
        "basename": "basename dir/name.txt .txt;dirname dir/file;dirname value",
        "pipeline": "cat input.txt | wc -l; printf warning >&2; exit 3",
        "wc": 'wc -clw input.txt; echo test | wc; printf "😀界" | wc -m',
        "cat": "cat input.txt;cat /mnt/skills/foo/SKILL.md",
        "tee": "printf hello | tee result;echo x|tee -a result;cat result",
        "paths": 'mkdir -p a/b; echo yes > a/b/file;mv a/b/file "a/中文 x";ls -1 a;cat "a/中文 x";rm -r a;ls',
        "nested": "echo x>sub/file;mv sub/file other/name;cat other/name",
        "readonly": "printf before; printf changed > /mnt/skills/foo/SKILL.md;printf after;cat /mnt/skills/foo/SKILL.md",
        "ro-parent": "printf changed > /mnt/data/../skills/foo/SKILL.md",
        "ro-rm": "rm /mnt/skills/foo/SKILL.md;mkdir /mnt/skills/foo/z",
        "no-os": "cat /etc/passwd; cat /proc/self/status;uname;date;cp x y; touch x",
        "tmp": "echo zz>/tmp/abc;cat /tmp/abc;echo x >/dev/null;printf ok",
        "remove": "cat input.txt > other;rm -f absent;rm input.txt;ls",
        "move": "mkdir stuff;mv input.txt stuff;cat stuff/input.txt",
        "noclobber": "printf a>one;printf b>two;mv -n one two;cat one two",
        "rm_invalid": "rm -z input.txt;cat input.txt",
        "if": "if [ -f input.txt ]; then echo yes;else echo no;fi",
        "loop": 'for i in a b c;do printf "%s " "$i";done',
        "test": "test ! -e temp && printf ok;[ -e input.txt ];echo $?",
        "boolean": "false;echo $?;true && echo ok;false || echo fallback;true || echo no",
        "pipefail": "set -o pipefail;false|true;echo $?",
        "echo": 'echo -n foo;echo -e "a\\nb";echo "上海🚀"',
        "format": 'printf "%04d:%s\\n" 7 七;printf "%s-" a b;printf "\\n"',
        "quoted": 'echo "a   b" \'x y\';x="nested space";printf "<%s>" "$x"',
        "substitution": 'v=$(cat input.txt|wc -l);echo "$v"; printf "%s" "$(printf yes)"',
        "glob": "echo *.txt;echo absent*",
        "grep": "grep -n a input.txt;grep -i C input.txt|wc -l;grep -c no input.txt",
        "cut": "cut -d, -f2 input.txt; echo abcdef|cut -c2-4",
        "head": 'head -n 2 input.txt;printf "ab\\ncd\\n"|head -c 2',
        "tail": "tail -1 input.txt; tail -n+2 input.txt",
        "sed": 'sed -n "2p" input.txt;sed "s/,/:/g" input.txt',
        "sort": 'sort -ru input.txt;printf "20\\n3\\n" |sort -n',
        "uniq": "sort input.txt|uniq -c",
        "tr": 'printf "A\\nB\\n"|tr "[:upper:]" "[:lower:]";echo abc|tr a-z A-Z',
        "permission": "cat /bad; ls /bad;cd /bad;rm /bad;mv /bad bad;mkdir /etc",
        "empty": "true",
        "no-network": "curl https://release.test/rev",
        "fd": "printf hello 1>&2; cat absent 2>&1",
        "pipeline_hidden": "echo hidden | wc -c; printf no >secret; v=$(printf HIDDEN); printf ok",
        "redirect_input": "wc -l <input.txt;cat <input.txt | head -1",
        "subshell": "(cd /tmp;pwd);pwd",
        "arithmetic": "v=3;echo $((v+2*4))",
        "brace": "echo {1..4};echo abc{.txt,.csv}",
        "function": 'f() { echo "Hello $1"; }; f world',
        "case": "x=ok;case $x in ok) echo good;; *)echo bad;; esac",
        "heredoc": "cat <<EOF\\nsample\\nEOF".replace("\\n", "\n"),
        "extended": 'x=test; if [[ "$x" == t* ]];then echo yes;fi',
        "bad_input": 'printf "broken',
        "long_ls": "ls -l input.txt",
        "help": "help | head -1",
    }.items():
        yield name, request(script)
    yield (
        "workspace",
        request(
            "printf content > name;cd /tmp; v=hidden; pwd",
            'pwd;echo "${v:-new}";cat name',
        ),
    )
    yield "sleep", request("printf a; sleep 0.02; printf b", stream=True)
    yield (
        "timed",
        request(
            "printf partial;printf dirty > temp; sleep 0.2;printf late",
            "printf next",
            timeout_ms=60,
            stream=True,
        ),
    )
    yield (
        "budget",
        request("printf '上海🚀abc'", "printf abcdef", stream=True, per_command=4),
    )
    yield "empty_budget", dict(request("printf hidden; exit 9"), output_characters=0)
    yield (
        "binary",
        dict(
            request("mkdir -p nested;cat raw>nested/copy;printf '上海🚀' >answer"),
            files=[file("/mnt/data/raw", bytes(range(256)))],
        ),
    )
    yield (
        "resource",
        request(
            'curl -fsS -H "Authorization: Bearer $KEY" https://release.test/revision > revision;cat revision',
            resource_env={"KEY": "opaque_handle"},
        ),
    )
    yield (
        "invalid_resource",
        request(
            'curl http://release.test/; curl -H "private" https://release.test/',
            resource_env={},
        ),
    )

    for name, script in {
        "while_read": 'cat input.txt | while read row;do echo "$row";done',
        "grep_extended": "printf 'one\\ntwo\\n' | grep -E '(one|two)'",
        "sort_key": 'printf "a b\\nb a\\n" |sort -k2',
        "sed_unterminated_line": "printf 'foo\\nbar' |sed 's/o/a/g'",
        "recursive_ls": "mkdir -p dir/sub;echo hi>dir/sub/file;ls -R dir",
        "translate_ascii": "echo HELLO |tr A-Z a-z",
        "loop_pipe": "for n in 1 2; do echo $n; done | wc -l",
        "if_redirect": "if true;then echo yes;fi >a;cat a",
        "conditional_pipe": "false && echo no |wc -l; exit 0",
        "increment": "i=0;while [ $i -lt 3 ];do echo $i;i=$((i+1));done",
        "chain": "echo before; echo hi | wc -c; echo after",
        "special": "x=s;echo -n $x; echo $0:$#",
        "grep_invert": "cat input.txt |grep -nv a | head -1",
        "truncate": "printf X >> x;cat x; >x;wc -c x",
        "terminal": "printf hi;printf err >&2;exit 3",
        "move_from_tmp": "echo hi> /tmp/file;mv /tmp/file ok;cat ok",
        "local": 'f() { local x=y;echo $1; };f a;echo "${x:-empty}"',
        "sort_uniq": "cat input.txt|cut -d, -f1|sort|uniq -c|sort -rn",
        "group_exit": "(echo hello;exit 4);echo $?",
        "alias_literal": 'alias hi="echo hi";hi',
        "long_listing": "ls -al /mnt/data;ls -l /mnt/data",
        "grep_word": "grep -F a input.txt;grep -w a input.txt",
        "pipeline_redirect": "echo hi >x;echo bad >x | false; cat x",
        "range": 'sort -n input.txt |uniq; grep "[a-z]" input.txt',
        "lines": "head -n 1 input.txt;tail -n 1 input.txt",
    }.items():
        yield name, request(script)

    for streaming in [False, True]:
        tag = "stream" if streaming else "final"
        for key, script in {
            "sub_no_loop": "v=$(printf hidden;break);printf end",
            "sub_capture": 'v=$(printf hidden;continue);echo "$v:$?"',
            "private_sub_break": 'for i in a b;do v=$(printf hidden;break);printf "$i";done',
            "private_sub_continue": 'for i in a b;do v=$(printf hidden;continue);printf "$i";done',
            "subshell_break": 'for i in a b;do (printf P;break);printf "$i";done',
            "subshell_continue": 'for i in a b;do (printf Q;continue);printf "$i";done',
            "private_pipe_break": 'for i in a b;do { printf hidden;break; }|wc -c; printf "$i";done',
            "private_pipe_continue": 'for i in a b;do { printf hidden;continue; }|wc -c; printf "$i";done',
            "no_loop_break": "printf A;break;echo end",
            "no_loop_continue": "printf B;continue;echo end",
            "subshell_tail": "printf left; (printf P;break;echo more);echo $?",
            "sub_tail": 'v=$(printf hidden;break;echo X);echo "$v:$?"',
            "sub_silent": "v=$(printf hidden;continue;echo X);printf hello",
            "break_output": "for i in a; do printf X; break; done >report",
            "continue_output": 'for i in a b; do printf "$i";continue; echo lost;done >report',
            "exit_prior": 'for i in a b; do printf "$i";[ "$i" = b ] && exit 3; done >report',
            "exit_branch": 'for i in a b; do printf "$i";if [ "$i" = b ]; then printf X;exit 2;fi; done',
            "break_nested": 'for i in a b; do printf "$i"; { printf Z;break; } >report; done',
            "break_branch": 'for i in a b; do printf "$i"; if [ "$i" = b ];then break;fi; echo X; done',
            "sed_suffix": "sed -i.bak s/a/z/ input.txt;cat input.txt.bak",
            "sed_multi_edit": "sed -i -e s/a/z/ -e s/z/P/ input.txt;cat input.txt",
            "sed_multi": "sed -e s/a/z/ -e s/z/P/ input.txt",
            "sed_multi_print": "sed -n -e 1p -e 3p input.txt",
            "grep_multi": "grep -e a -e c input.txt",
            "grep_multi_number": "grep -e a -e c -n input.txt",
            "continue_channels": 'printf before;for i in a b; do printf "$i"; echo hey >&2; continue;done;echo last',
            "redirect_exit": "{ printf new; exit 0; } >report",
            "sub_exit": 'v=$(printf x;exit 0);echo "$v"',
            "sub_status": "printf hi; v=$(printf xx;exit 3);echo $?:$v",
            "printf_exit": "printf a;printf b;exit 2",
            "sed_inline": "sed -i 's/a/b/' input.txt",
            "sed_inline_read": "printf x >in;sed -i s/x/ab/ in;cat in",
            "sed_ro": 'sed -i "s/A/Z/" /mnt/skills/foo/SKILL.md',
            "grep_substring": 'printf "ab\\na\\na1 a\\n" | grep -w a',
            "grep_unknown": "grep --bogus hello input.txt",
            "bad_option": "cat -z input.txt",
        }.items():
            yield tag + "/" + key, request(script, stream=streaming)
        for key, script in {
            "mixed": "printf E >&2;printf O",
            "mixed_utf8": "printf 界 >&2;printf 上",
            "mixed_timeout": "printf E >&2;printf O;sleep 0.2",
        }.items():
            yield (
                tag + "/" + key,
                request(script, stream=streaming, per_command=1, timeout_ms=70),
            )
        yield (
            tag + "/private_redirect",
            request("f() { printf X; exit 2; };f >file;echo no", stream=streaming),
        )


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def neg(exe):
    rejected = []
    for name, req in {
        "condition_limit": request("while continue; do echo never; done"),
        "empty": request(),
        "too_many": request(*(["true"] * 65)),
        "too_long": request("x" * 65537),
        "negative": dict(request("pwd"), output_characters=-1),
        "total": dict(request("pwd", "pwd", per_command=10), output_characters=2),
        "nul": request("echo x\0"),
        "loop": request("echo x>dirty;while true;do :;done"),
        "commands": request("echo x>dirty;" + "true;" * 513),
        "expansion": request("echo x>dirty;echo {1..8192}"),
        "output": request("printf '%65536s' " + ("1 " * 18)),
        "nesting": request("(" * 35 + "pwd" + ")" * 35),
    }.items():
        row = run(exe, req)
        assert row["rc"] == 4 and row["result"] is None, (name, row["rc"])
        rejected.append(name)
    for name, files in [
        ("repeated", [file("/mnt/data/a")] * 2),
        ("readonly_data", [file("/mnt/data/name", writable=False)]),
        ("writable_skill", [file("/mnt/skills/a")]),
        ("outside", [file("/tmp/a")]),
        ("noncanonical", [file("/mnt/data/a/../b")]),
        ("bad_encoding", [dict(file("/mnt/data/a"), data="%%%%")]),
        ("ancestor_is_file", [file("/mnt/data/a"), file("/mnt/data/a/b")]),
        ("too_large", [file("/mnt/data/huge", b"a" * ((8 << 20) + 1))]),
    ]:
        row = run(exe, dict(request("echo x>dirty"), files=files))
        assert row == dict(rc=4, frames=[], result=None), name
        rejected.append(name)
    for stream in (True, False):
        row = run(
            exe,
            request("printf x >dirty;printf pending", "printf too_late", stream=stream),
            cancel=True,
        )
        assert row["rc"] == 4 and len(row["frames"]) == 1 and row["result"] is None
        rejected.append("cancel_stream" if stream else "cancel_terminal")
    assert run(exe, request("echo fresh"))["frames"][0]["stdout"] == "fresh\n"
    return rejected


if __name__ == "__main__":
    if not __debug__ or not os.geteuid():
        raise SystemExit("unprivileged user with assertions required")
    old, new, out = map(Path, sys.argv[1:])
    asset = old.parent / "hosted-shell/shell.js"
    assert (
        digest(asset)
        == Path("src/server/contracts/shell_workspace.sha256").read_text().strip()
    )
    assert not (new.parent / "hosted-shell").exists()
    same = []
    diff = []
    changed = []
    for name, req in cases():
        a, b = run(old, req), run(new, req)
        if "/private_sub_" in name or "/private_pipe_" in name:
            # The reference lets child loop control escape to the outer loop.
            # Neither captured data nor pipeline input belongs in public frames.
            assert a["rc"] == b["rc"] == 0
            assert a["frames"][-1]["stdout"] == "hidden" * (
                1 if name.endswith("_break") else 2
            )
            expected = "ab" if "/private_sub_" in name else "6\na6\nb"
            row = dict(stdout=expected, stderr="")
            frames = [dict(index=0, **row)] if req["stream"] else []
            assert b["frames"] == frames + [
                dict(**row, outcome=dict(type="exit", exit_code=0))
            ]
            assert b["result"] == dict(files=[])
            changed.append(name)
            continue
        if a == b and a["rc"] == 0:
            same.append(name)
            if name.endswith(("/exit_prior", "/break_output", "/continue_output")):
                report = b"X" if name.endswith("/break_output") else b"ab"
                assert b["result"] == dict(
                    files=[
                        dict(
                            path="/mnt/data/report",
                            data=base64.b64encode(report).decode(),
                        )
                    ]
                )
                assert not b["frames"][-1]["stdout"]
            if name.endswith("/sed_multi_edit"):
                assert b["frames"][-1]["stdout"] == "P,b\nc,d\nP,b\n"
            if name.endswith("/sed_suffix"):
                assert [row["path"] for row in b["result"]["files"]] == [
                    "/mnt/data/input.txt"
                ]
                assert b["frames"][-1]["outcome"]["exit_code"] == 1
            if name == "timed":
                assert (
                    a["result"] == {"files": []} and a["frames"][-1]["stdout"] == "next"
                )
            continue
        changed.append(name)
        if name.endswith("/private_redirect"):
            # The old engine exposes redirected output when a function exits.
            # Require the intended file content and no stdout in either mode.
            assert a["rc"] == b["rc"] == 0 and a["frames"][-1]["stdout"] == "X"
            assert b["frames"] == [
                dict(stdout="", stderr="", outcome=dict(type="exit", exit_code=2))
            ]
            assert b["result"] == dict(files=[dict(path="/mnt/data/file", data="WA==")])
            continue
        if name == "help":
            assert a["frames"][0]["stdout"] == "just-bash shell builtins\n"
            assert b["frames"][0]["stdout"] == "q4t shell builtins\n"
            a["frames"][0]["stdout"] = b["frames"][0]["stdout"]
            assert a == b and b["rc"] == 0
        else:
            print(name, *[str(v)[:212] for v in (a, b)], flush=True)
            diff.append(name)
    assert not diff, diff
    denied = neg(new)
    out.write_text(
        json.dumps(
            dict(
                previous=digest(old),
                asset=digest(asset),
                candidate=digest(new),
                same=same,
                changed=changed,
                rejected=denied,
            ),
            indent=2,
        )
        + "\n"
    )
    print(
        "PASS",
        len(same),
        "equal,",
        len(changed),
        "checked differences,",
        len(denied),
        "rejections",
    )
