"""No log line of the server's carries a person's words, a token or an address (24 Dec 2026).

Words have no shape `cloud/app/utils/redact.py` could take out, so they are kept out where they
would be logged: a call to a logger (`logger.info(...)` and the rest) whose arguments, or the
values an f-string puts in its first, name what is private (`PRIVATE`: a variable, an attribute,
a key read with `[...]` or `.get(...)`). A line that only looks so (a count called `said`, a
yes or no called `user_text`) carries `# gate: not private` and why, on the line itself.
"""

from __future__ import annotations

import ast
from pathlib import Path

LEVELS = frozenset({"debug", "info", "warning", "warn", "error", "exception", "critical", "log"})
# What a person said or wrote, and what opens an account or reaches a person.
PRIVATE = frozenset({
    "text", "body", "content", "prompt", "transcript", "reply", "question", "answer", "words",
    "utterance", "user_text", "request_text", "said", "message", "messages", "query",
    "email", "phone", "password", "secret", "token", "access_token", "refresh_token",
    "push_token", "device_token",
})
MARK = "# gate: not private"


def _is_logger(func: ast.expr) -> bool:
    if not isinstance(func, ast.Attribute) or func.attr not in LEVELS:
        return False
    owner = func.value
    name = owner.id if isinstance(owner, ast.Name) else owner.attr if isinstance(owner, ast.Attribute) else ""
    return "log" in name.lower()


def _named(node: ast.expr) -> str:
    """The name a value is read by: `text`, `row.text`, `row["text"]`, `row.get("text")`, `text[:80]`."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        key = node.slice
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            return key.value
        return _named(node.value)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
            and node.args and isinstance(node.args[0], ast.Constant)):
        return str(node.args[0].value)
    return ""


def _values(call: ast.Call) -> list[ast.expr]:
    out: list[ast.expr] = []
    for i, arg in enumerate(call.args):
        if isinstance(arg, ast.JoinedStr):
            out += [v.value for v in arg.values if isinstance(v, ast.FormattedValue)]
        elif i:
            out.append(arg)
    return out


def in_file(path: Path, source: str) -> list[tuple[int, str]]:
    """(line, name) for each private value a logger call is given."""
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        return []   # ruff says it
    lines = source.splitlines()
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and _is_logger(node.func)):
            continue
        for value in _values(node):
            name = _named(value)
            if name.lower() in PRIVATE and MARK not in lines[value.lineno - 1]:
                found.append((value.lineno, name))
    return found


def in_tree(root: Path, files: list[str]) -> list[tuple[str, int, str]]:
    """Every server file's private values given to a logger: (path, line, name)."""
    out = []
    for rel in files:
        if not (rel.startswith("cloud/") and rel.endswith(".py")):
            continue
        path = root / rel
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        out += [(rel, line, name) for line, name in in_file(path, source)]
    return out
