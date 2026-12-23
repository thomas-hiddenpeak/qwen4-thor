"""Cross-node rules for the native Chat and Responses generation dialect."""
import re
from urllib.parse import unquote

from jsonschema import ValidationError

_JSON_TYPES = ("null", "boolean", "object", "array", "number", "integer", "string")


class SchemaCapacityError(ValidationError):
    """A fixed native limit that cannot fall back to advisory generation."""


def _pointer(ref):
    """Match schema_graph.cpp Pointer, decoding the URI before JSON Pointer."""
    if not isinstance(ref, str) or not ref.startswith("#") or re.search(r"%(?![0-9A-Fa-f]{2})", ref):
        return None
    try:
        path = unquote(ref[1:], errors="strict")
    except UnicodeError:
        return None
    if not path:
        return ()
    if not path.startswith("/") or re.search(r"~(?![01])", path):
        return None
    return tuple(part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/"))


def _children(node):
    # No schemas in default, examples, const or enum. Definitions are checked
    # even if unused, but only contribute to effective depth via a reference.
    for key in ("properties", "$defs"):
        table = node.get(key)
        if isinstance(table, dict):
            for name, child in table.items():
                yield (key, name), child
    if isinstance(node.get("anyOf"), list):
        for i, child in enumerate(node["anyOf"]):
            yield ("anyOf", i), child
    if "items" in node:
        yield ("items",), node["items"]
    if isinstance(node.get("additionalProperties"), dict):
        yield ("additionalProperties",), node["additionalProperties"]


def _walk(root, field, result):
    stack = [((), root, 0)]
    count = properties = 0
    while stack:
        path, node, level = stack.pop()
        if result and isinstance(node, bool):
            node = {}  # A boolean result subschema is a referenceable leaf.
        if not isinstance(node, dict):
            continue  # The recursive schemaNode definition checks shape.
        count += 1
        if count > 20000 or level > 64:
            raise SchemaCapacityError("schema graph capacity exceeded", path=[field, *path])
        children = []
        for suffix, child in _children(node):
            if suffix[0] == "properties":
                properties += 1
                if properties > 5000:
                    raise ValidationError("schema exceeds 5000 properties", path=[field, *path, "properties"])
            children.append((path + suffix, child, level + 1))
        stack.extend(reversed(children))
        yield path, node


def length_counter_reached(shape, root, error):
    """Decide whether Definition reaches the offending length keyword."""
    _, *path, key = error.absolute_path
    nodes = dict(_walk(root, "parameters", False))
    paths = {tuple(map(str, p)) for p in nodes}
    for current, node in nodes.items():
        target = current == tuple(path)
        if target:
            # Type is checked first. Other fields are processed in wire
            # order, before requiring items or checking the effective root.
            keys = list(node)
            typed = bool(node.keys() & {"type", "$ref", "anyOf", "const", "enum"})
            keep = set(keys[:keys.index(key) + 1]) | {"type"}
            node = {k: v for k, v in node.items() if k in keep}
        if "$ref" in node and _pointer(node["$ref"]) not in paths:
            return False
        for issue in shape.iter_errors(node):
            if target:
                if issue.validator == "maximum" and list(issue.path) == [key]:
                    continue
                if not issue.path and (issue.validator == "required" or
                                       (issue.validator == "anyOf" and typed)):
                    continue
            return False
        if target:
            return True
    return False


def _verify(validator, field, spec, *, result=False):
    root = spec[field]
    nodes = dict(_walk(root, field, result))
    # Only paths of actual schema nodes can be referenced. Decimal indices
    # reject noncanonical array pointers without coercing object keys like 01.
    paths = {tuple(map(str, path)): path for path in nodes}
    targets = {}
    characters = enums = 0
    for path, node in nodes.items():
        def fail(key, reason, *tail):
            raise ValidationError(reason, path=[field, *path, key, *tail])

        if "$ref" in node:
            target = paths.get(_pointer(node["$ref"]))
            if target is None:
                fail("$ref", "reference must resolve to a local schema")
            targets[path] = target

        kind = node.get("type")
        kinds = kind if isinstance(kind, list) else [kind] if isinstance(kind, str) else []
        props = node.get("properties", {})
        if not result and isinstance(props, dict) and ("properties" in node or (
                "object" in kinds and "$ref" not in node and "anyOf" not in node)):
            required = node.get("required", [])
            if isinstance(required, list):
                for i, key in enumerate(required):
                    if not isinstance(key, str) or key not in props:
                        fail("required", "required entry must name a declared property", i)
                if spec.get("strict") is True and len(set(required)) != len(props):
                    fail("required", "strict objects require every property")
        for key in ("properties", "$defs"):
            if isinstance(node.get(key), dict):
                characters += sum(len(name) for name in node[key] if isinstance(name, str))
        for key in ("enum", "const"):
            if key not in node:
                continue
            values = node[key] if key == "enum" else [node[key]]
            if not isinstance(values, list):
                continue
            if key == "enum":
                enums += len(values)
                if enums > 1000:
                    fail(key, "schema exceeds 1000 enum values")
            length = sum(len(value) for value in values if isinstance(value, str))
            if len(values) > 250 and length > 15000:
                fail(key, "large enum exceeds 15000 characters")
            characters += length
            if kinds and all(isinstance(k, str) and k in _JSON_TYPES
                             for k in kinds):
                for i, value in enumerate(values):
                    if not any(validator.is_type(value, k) for k in kinds):
                        fail(key, "value does not match declared type", *([i] if key == "enum" else []))
        if characters > 120000:
            raise ValidationError("schema exceeds 120000 constrained characters", path=[field, *path])
        for suffix in ("Length", "Items"):
            lo, hi = node.get("min" + suffix), node.get("max" + suffix)
            if validator.is_type(lo, "integer") and validator.is_type(hi, "integer") and lo > hi:
                fail("min" + suffix, "minimum exceeds maximum")

    effective = ()
    seen = set()
    while effective in targets:
        if len(seen) >= 64:
            raise SchemaCapacityError("root reference traversal exhausted", path=[field, "$ref"])
        if effective in seen:
            raise ValidationError("invalid root reference chain", path=[field, "$ref"])
        seen.add(effective)
        effective = targets[effective]
    if not result and (nodes[effective].get("type") != "object" or "anyOf" in nodes[effective]):
        raise ValidationError("effective root must be an object without anyOf", path=[field, "type"])

    # Match native traversal order and allow productive recursion. A node
    # reached at a greater depth must be checked again with that depth.
    active, depths = set(), {}

    def visit(path, depth):
        if path in active or path not in nodes:
            return
        if len(active) >= 64:
            raise SchemaCapacityError("reference traversal exhausted", path=[field, *path])
        if depth > (64 if result else 10):
            raise ValidationError("schema depth exceeded", path=[field, *path])
        if depths.get(path, -1) >= depth:
            return
        depths[path] = depth
        active.add(path)
        if path in targets:
            visit(targets[path], depth)
        for suffix, _ in _children(nodes[path]):
            if suffix[0] != "$defs":
                visit(path + suffix, depth + (suffix[0] != "anyOf"))
        active.remove(path)

    visit((), 0)


def generation_schema(validator, field, spec, schema):
    """Validate one response schema or one enabled strict function."""
    if not isinstance(spec, dict) or not isinstance(spec.get(field), dict):
        return
    try:
        _verify(validator, field, spec)
    except ValidationError as error:
        yield error


def tool_result_schema(validator, field, spec, schema):
    """Open schemas for returned values and tool discovery parameters."""
    if not isinstance(spec, dict) or not isinstance(spec.get(field), dict):
        return
    try:
        _verify(validator, field, spec, result=True)
    except ValidationError as error:
        yield error
