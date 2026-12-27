"""Every place the backend opens a collection, read from the code: which file and function,
which collection, and whether through one account's scope (`utils/tenant_db`) or raw."""
import ast
import functools
import pathlib
from typing import List, NamedTuple, Optional

APP = pathlib.Path(__file__).resolve().parents[1] / "cloud" / "app"

# Making or reading indexes is the raw handle's one free use (`tenant_db`'s rule).
_INDEX_WORK = {"create_index", "create_indexes", "drop_index", "index_information", "list_indexes",
               "list_search_indexes", "create_search_index", "update_search_index"}


# What opens a collection in an account's scope, and which argument names it.
_SCOPED = {"scoped": 1, "scoped_for": 2, "coll": 0}


class Opened(NamedTuple):
    file: str
    function: str
    name: Optional[str]   # None: a name the code only knows as it runs
    raw: bool
    index_only: bool
    line: int


def _module(path):
    return ".".join(("app", *path.relative_to(APP).with_suffix("").parts)).removesuffix(".__init__")


def _assigned(tree):
    """(NAME, value) for every module-level assignment, a tuple's names one by one."""
    for node in tree.body:
        targets = (node.targets if isinstance(node, ast.Assign)
                   else [node.target] if isinstance(node, ast.AnnAssign) else [])
        for target in targets:
            both = (zip(target.elts, node.value.elts)
                    if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple)
                    else [(target, node.value)])
            yield from ((t.id, v) for t, v in both if isinstance(t, ast.Name))


def _with_imports(trees):
    """path -> NAME -> value, its own string constants and the ones it imports by name."""
    own = {path: {name: v.value for name, v in _assigned(tree)
                  if isinstance(v, ast.Constant) and isinstance(v.value, str)}
           for path, tree in trees.items()}
    by_module = {_module(path): names for path, names in own.items()}
    known, modules = {}, {}
    for path, tree in [*trees.items()] * 2:     # twice: a name may be imported from an alias
        known[path], modules[path] = {}, {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    here = alias.asname or alias.name
                    if alias.name in by_module.get(node.module, {}):
                        known[path][here] = by_module[node.module][alias.name]
                    elif f"{node.module}.{alias.name}" in by_module:
                        modules[path][here] = by_module[f"{node.module}.{alias.name}"]
        for name, value in _assigned(tree):     # BOARDS = _base.BOARDS
            read = _name(value, {**known[path], **own[path]}, modules[path])
            if read:
                own[path][name] = read
        known[path].update(own[path])
    return known, modules


def _is_db(node):
    if isinstance(node, ast.Name):
        return node.id.endswith("db")
    if isinstance(node, ast.Attribute):
        return node.attr.endswith("db")
    if isinstance(node, ast.Call):
        return _called(node) == "get_db"
    if isinstance(node, ast.IfExp):
        return _is_db(node.body)
    return False


def _called(call):
    return getattr(call.func, "id", None) or getattr(call.func, "attr", None)


def _name(node, known, modules):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return known.get(node.id)
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return modules.get(node.value.id, {}).get(node.attr)
    if isinstance(node, ast.JoinedStr):     # f"{_BUCKET}.files"
        parts = [p.value if isinstance(p, ast.Constant) else _name(p.value, known, modules)
                 for p in node.values]
        return "".join(parts) if all(isinstance(p, str) for p in parts) else None
    return None


def _scoped_name(call):
    """The argument that names the collection when ``call`` opens one in an account's scope."""
    wanted = _SCOPED.get(_called(call))
    if wanted is None or len(call.args) <= wanted:
        return None
    if _called(call) == "coll" and getattr(getattr(call.func, "value", None), "id", None) != "_base":
        return None
    return call.args[wanted]


class _File:
    """One file's openings; ``handed``: its functions that open the collection their caller
    names, with which argument names it and whether they open it raw."""

    def __init__(self, path, tree, known, modules):
        self.path, self.tree, self.known, self.modules = path, tree, known, modules
        self.parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        self.handed, self.found = {}, []

    def add(self, node, name, raw):
        up, function = self.parent.get(node), "(module)"
        index_only = isinstance(up, ast.Attribute) and up.attr in _INDEX_WORK
        raw = raw and not (isinstance(up, ast.Call) and _called(up) == "ScopedCollection")
        while up is not None and not isinstance(up, (ast.FunctionDef, ast.AsyncFunctionDef)):
            up = self.parent.get(up)
        if up is not None:
            function, takes = up.name, [a.arg for a in up.args.args]
            if isinstance(name, ast.Name) and name.id in takes:
                self.handed[function] = (takes.index(name.id), raw)
        self.found.append(Opened(str(self.path.relative_to(APP)), function,
                                 _name(name, self.known, self.modules), raw, index_only, node.lineno))

    def read(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Subscript) and _is_db(node.value):
                self.add(node, node.slice, True)
            elif isinstance(node, ast.Attribute) and _is_db(node.value) and not node.attr.startswith("_"):
                up = self.parent.get(node)
                if not (isinstance(up, ast.Call) and up.func is node):   # not mongo_db.command(...)
                    self.add(node, ast.Constant(node.attr), True)
                elif node.attr in ("get_collection", "create_collection") and up.args:
                    self.add(node, up.args[0], True)
            elif isinstance(node, ast.Call) and _scoped_name(node) is not None:
                self.add(node, _scoped_name(node), False)
            elif isinstance(node, ast.Call) and _called(node) == "GridFS":
                for kw in node.keywords:
                    if kw.arg == "collection":
                        files = ast.JoinedStr([ast.FormattedValue(kw.value, -1), ast.Constant(".files")])
                        self.add(node, files, True)

    def read_callers(self, by_module):
        """The collections named to this file's own such functions, and to the ones it imports."""
        handed = dict(self.handed)
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ImportFrom) and node.module in by_module:
                theirs = by_module[node.module].handed
                handed.update({a.asname or a.name: theirs[a.name] for a in node.names
                               if a.name in theirs and a.name not in _SCOPED})
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call) and _called(node) in handed and _scoped_name(node) is None:
                at, raw = handed[_called(node)]
                if len(node.args) > at:
                    self.add(node, node.args[at], raw)


@functools.lru_cache(maxsize=1)
def opened() -> List[Opened]:
    trees = {path: ast.parse(path.read_text(encoding="utf-8")) for path in sorted(APP.rglob("*.py"))}
    known, modules = _with_imports(trees)
    files = [_File(path, tree, known[path], modules[path]) for path, tree in trees.items()]
    for file in files:
        file.read()
    by_module = {_module(file.path): file for file in files}
    for file in files:
        file.read_callers(by_module)
    return [o for file in files for o in file.found]
