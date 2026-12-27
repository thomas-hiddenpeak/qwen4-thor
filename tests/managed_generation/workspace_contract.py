"""Compare the real exec worker protocols on synthetic, private workspaces."""

import base64
import hashlib
import json
import os
import select
import signal
import socket
import struct
import sys
import textwrap
from pathlib import Path


def run(binary, kind, request, *, reject=False):
    data = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode()
    reader, writer = socket.socketpair()
    with reader, writer:
        reader.settimeout(12)
        actions = [(os.POSIX_SPAWN_DUP2, writer.fileno(), 3)]
        child = os.posix_spawn(
            binary,
            [str(binary), "--" + kind + "-worker", str(os.getpid()), str(1 << 30)],
            {"PATH": "/nonexistent"},
            file_actions=actions,
        )
        writer.close()
        try:
            reader.sendall(struct.pack("=Q", len(data)) + data)
            output = bytearray()
            while part := reader.recv(65536):
                output.extend(part)
                assert len(output) <= 32 << 20
            fd = os.pidfd_open(child)
            try:
                if not select.select([fd], [], [], 3)[0]:
                    raise TimeoutError("worker did not exit after socket EOF")
            finally:
                os.close(fd)
        except BaseException:
            os.kill(child, signal.SIGKILL)
            raise
        finally:
            _, status = os.waitpid(child, 0)
    if reject:
        assert os.waitstatus_to_exitcode(status) == 4 and not output, status
        return
    assert not status and output, (kind, status, len(output))
    return json.loads(output)


def file(path, raw=b"42", writable=True):
    return dict(path=path, data=base64.b64encode(raw).decode(), writable=writable)


def python_cases():
    skill = file("/mnt/skills/doc/SKILL.md", writable=False)
    data = file("/mnt/data/input.txt", b"line1\nline2\n")
    for name, code in {
        "double_root": "open('//mnt/data/input.txt','w')",
        "double_parent": "open('//mnt/a/../data/input.txt','w')",
        "triple_root": "print(open('///mnt/data/input.txt').read())",
        "bytes_path": "open(b'input.txt')",
        "bad_mode": "open('input.txt',None)",
        "builtins": "print(__builtins__['len']([1,2]))",
        "source_utf8": "# coding: latin-1\nprint('上海')",
        "source_nul": "print('stop')\0",
        "open": """
            from pathlib import Path
            print(Path('/mnt/skills/doc/SKILL.md').read_text())
            Path('answer.txt').write_text('上海🧪')
            print(Path('answer.txt').read_bytes().hex())
        """,
        "directories": """
            import os, pathlib
            from pathlib import Path
            Path('中文/nested').mkdir(parents=True)
            os.chdir('中文')
            Path('nested/a').write_text('x')
            print(os.getcwd(),os.listdir(),Path('.').is_dir())
            with os.scandir('.') as it:
                for item in it:
                    print(item.name,item.path,os.fspath(item),item.inode(),item.is_dir(),
                          item.is_file(),item.is_symlink(),item.stat().st_mode)
            print(sorted(map(str,Path('..').rglob('a'))))
        """,
        "binary": """
            import io
            with open('bytes','w+b') as f:
                f.seek(4)
                f.write(b'abcd')
                f.seek(-3,2)
                f.write(memoryview(b'12'))
                f.truncate(9)
                f.seek(0)
                data=bytearray(10)
                print(f.readinto(data),data.hex(),f.tell(),f.read())
                print(f.seekable(),f.readable(),f.writable())
        """,
        "append": """
            with open('input.txt','a+b') as a,open('input.txt','rb') as b:
                a.seek(0)
                a.write(b'extra')
                print(a.tell(),b.read(),a.name,a.mode)
                a.truncate(5)
                b.seek(0)
                print(b.read())
        """,
        "paths": """
            import pathlib,os
            for item in ('not_here','/etc/hosts','/mnt/skills/doc/SKILL.md'):
                p=pathlib.Path(item)
                print(p.exists(), p.is_dir(),p.is_file())
            for path in ('../blocked','/tmp/blocked','/mnt/skills/doc/SKILL.md','nested/miss'):
                try: open(path,'w')
                except OSError as e: print(type(e).__name__, e.errno, e.filename)
            try: os.remove('/mnt/skills/doc/SKILL.md')
            except PermissionError as e: print(e.errno,e.filename)
        """,
        "delete": """
            import os, pathlib
            open('z','x').close()
            open('temp','w').close()
            os.unlink('temp')
            os.remove('input.txt')
            print(os.listdir('/mnt/data'))
        """,
        "csv_zip": """
            import csv,zipfile,statistics
            with open('input.txt') as f:
                print(list(csv.reader(f)),statistics.mean([1,2,3]))
            with zipfile.ZipFile('a.zip','w') as z:
                z.writestr(zipfile.ZipInfo('result.txt'),b'answer')
            with zipfile.ZipFile('a.zip') as z: print(z.read('result.txt'))
        """,
        "log": """
            import sys
            print('out',end=' ')
            sys.stderr.write('err')
            raise ValueError('message')
        """,
        "log_bound": "print('界'*21846)",
        "file_bound": "open('over','wb').write(b'x'*(8*1024*1024+1))",
        "count_bound": "for i in range(257):open(str(i),'w').close()",
        "total_bound": """
            for i in range(2):
                with open(str(i),'wb') as f: f.write(b'z'*(8<<20))
        """,
        "readonly": """
            import os
            try: os.mkdir('/mnt/skills/temp')
            except OSError as e: print(type(e).__name__,e.errno,e.filename)
            open('/mnt/skills/doc/SKILL.md','w')
        """,
        "blocked_touch": "import pathlib;pathlib.Path('z').touch()",
        "lookup_error": "open('missing')",
        "no_changes": """
            with open('input.txt','w') as f:f.write('line1\\nline2\\n')
        """,
        "time_of_error": "open('before','w').write('ok');raise SystemExit(5)",
        "modes": """
            for mode in ('rbt','rr','+','qa','x'):
                try: open('input.txt',mode)
                except Exception as e: print(type(e).__name__,str(e))
        """,
        "codec": """
            with open('unicode','w',encoding='utf-8',newline='\\r\\n') as f:f.write('测\\n')
            print(open('unicode','rb').read().hex())
            try:open('unicode',encoding='ascii').read()
            except UnicodeDecodeError:print('ascii')
        """,
    }.items():
        yield name, dict(files=[skill, data], code=textwrap.dedent(code).strip())
    for name, expr in {
        "grade": "0.25 if sample['answer']==item['truth'] else 0.75",
        "grade_builtin": "__builtins__['len'](sample)",
        "grade_int": "item['large']==9007199254740993",
        "grade_invalid": "float('inf')",
        "grade_error": "1/0",
        "grade_type": "'0.9'",
    }.items():
        yield (
            name,
            dict(
                files=[],
                code="def grade(sample,item): return " + expr,
                grader=dict(
                    sample={"answer": "ok"},
                    item={"truth": "ok", "large": 9007199254740993},
                ),
            ),
        )


def programs():
    tools = [
        dict(key=".a", name="a", type="function"),
        dict(key="ns.b", name="b", type="function", namespace="ns"),
    ]
    for name, code in {
        "clock": "class D extends Date{};text([Date(),Date.now(),+new Date(),+new Date(123),new D() instanceof D,+new D(),Date.prototype.constructor===Date])",
        "random": "text([Math.random(), Math.random(), Math.random()])",
        "descriptors": 'text([Object.isFrozen(tools),Object.isFrozen(tools.ns),Object.isFrozen(tools.a),Object.getOwnPropertyDescriptor(Date,"now").configurable])',
        "throw": "try{Date.now=()=>1}catch{};text(Date.now())",
        "parallel": "const a=tools.a({id:1}),b=tools.ns.b({id:2});text(await Promise.all([a,b]))",
        "serial": "const a=tools.a({id:1}),b=tools.ns.b({id:2});text(await Promise.all([a,b]))",
        "serial_error": "await tools.a().catch(()=>{});text(await tools.a({id:3}))",
        "serial_names": "text(await tools.a({names:[Math.random.name,Date.now.name,tools.a.name]}))",
        "serial_mutation": "const arg={id:2};const x=tools.a(arg);arg.id=4;text(await x)",
        "serial_throw": 'await tools.a(1,2).catch(()=>{});text("ok")',
    }.items():
        yield (
            name,
            dict(
                code=code,
                seed=4294967295,
                epoch_ms=1720000000123,
                tools=tools,
                calls=[],
                results=[],
                parallel=not name.startswith("serial"),
            ),
        )


def test(old, new):
    cases = []

    def match(label, kind, request):
        first = run(old, kind, request)
        second = run(new, kind, request)
        if first != second:
            raise AssertionError((label, str(first)[:280], str(second)[:280]))
        cases.append(label)
        return second

    for name, request in python_cases():
        value = match(name, "hosted-python", request)
        failed = name in {
            "double_root",
            "double_parent",
            "bytes_path",
            "bad_mode",
            "source_nul",
            "log",
            "log_bound",
            "file_bound",
            "count_bound",
            "total_bound",
            "readonly",
            "lookup_error",
            "blocked_touch",
            "time_of_error",
            "grade_invalid",
            "grade_error",
            "grade_type",
        }
        assert value["error"] == failed, (name, str(value)[:200])
        if name.startswith("double_"):
            assert value["files"] == [] and value["logs"].startswith("PermissionError:")
        if name == "grade":
            assert value["score"] == 0.25
        if name == "grade_int":
            assert value["score"] == 1
    for name, request in programs():
        for i in range(4):
            value = match(name + "/" + str(i), "program", request)
            if value["status"] == "completed":
                break
            assert value["status"] == "suspended", (name, value)
            request["calls"] = value["calls"]
            request["results"].append(dict(index=i, value="value" + str(i)))
        else:
            raise AssertionError(name)
    for name, files in [
        ("duplicate", [file("/mnt/data/a")] * 2),
        ("not_canonical", [file("/mnt/data/../data/name")]),
        ("bad_root", [file("/tmp/a")]),
        ("skill_writable", [file("/mnt/skills/a")]),
        ("bad_encoding", [dict(file("/mnt/data/a"), data="%%%%")]),
    ]:
        run(new, "hosted-python", dict(code="print(42)", files=files), reject=True)
        cases.append("reject/" + name)
    return cases


if __name__ == "__main__":
    if not __debug__ or os.geteuid() == 0:
        raise SystemExit("run as an unprivileged user with assertions")
    old, new, output = map(Path, sys.argv[1:])
    cases = test(old, new)
    digest = lambda file: hashlib.sha256(file.read_bytes()).hexdigest()
    Path(output).write_text(
        json.dumps(
            dict(previous=digest(old), candidate=digest(new), cases=cases), indent=2
        )
        + "\n"
    )
    print("PASS", len(cases), "cases")
