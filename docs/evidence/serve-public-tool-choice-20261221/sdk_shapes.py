"""Read the pinned SDK declarations without any network or runtime tool use."""
import ast
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


def identify(tag, location):
    python = tag.startswith("python-")
    root = (next(location.parents[1].glob("lib/python*/site-packages/openai/types/responses"))
            if python else location / "resources/responses")
    files = {}

    def read(name):
        text = (root / name).read_text()
        files[name] = sha256(text.encode()).hexdigest()
        return text

    if python:
        assert '"local_shell"' in read("tool_param.py")
        assert '"local_shell"' not in read("tool_choice_types_param.py")
        assert "Iterable[Dict[str, object]]" in read("tool_choice_allowed_param.py")
        names = ["response_create_params.py", "input_token_count_params.py"]
    else:
        source = read("responses.d.ts")
        assert "type: 'local_shell';" in source
        types = source.split("interface ToolChoiceTypes {", 1)[1].split("}", 1)[0]
        assert "type:" in types and "'local_shell'" not in types
        names = ["responses.d.ts", "input-tokens.d.ts"]

    for filename in names:
        text = read(filename)
        if python:
            choices = [node for node in ast.parse(text).body if isinstance(node, ast.AnnAssign)
                       and isinstance(node.target, ast.Name) and node.target.id == "ToolChoice"]
            choice, = choices
            options = [ast.unparse(choice.value)]
            assert re.search(r"tool_choice: (?:Optional\[)?ToolChoice\b", text)
        else:
            options = [line for line in text.splitlines() if "tool_choice?:" in line and "ToolChoice" in line]
            assert options
        for option in options:
            assert "ToolChoiceShell" in option and "ToolChoiceApplyPatch" in option
            assert "ToolChoiceAllowed" in option and "ToolChoiceTypes" in option
            assert "LocalShell" not in option and "local_shell" not in option
    return dict(files=files, typed_choices=["shell", "apply_patch", "allowed_tools"],
                local_shell_declaration=True, direct_local_shell_in_choice=False)


if __name__ == "__main__":
    assert __debug__
    sdk = json.loads(Path(sys.argv[1]).read_bytes())
    print(json.dumps({tag: identify(tag, Path(location)) for tag, location in sdk.items()}, indent=2))
