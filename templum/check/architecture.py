"""The layers of a project and the way its parts are put together.

Only what ruff and ty cannot check. ruff has a rule about private imports
(PLC2701), but it is silent about those within one package.
"""

import ast
import builtins
import re
from collections.abc import Iterator

from templum.check.code import Class, Code, Module, read_import

_HTTP = ("fastapi", "starlette", "templum.runtime.http")
# A verifier of the project is not a route: it only reads a token.
_NOT_HTTP = (
    "templum.runtime.http.BaseTokenVerifier",
    "templum.runtime.http.InvalidToken",
    "templum.runtime.http.StaticTokenVerifier",
    "templum.runtime.http.authentication",
)
_ROUTER_LAYER = {"router", "access"}
# What other services may know of a subservice.
_KNOWN_OF_SUBSERVICE = {"schemas", "exceptions"}
_WIRING = ("setup", "api", "config")
_DRIVERS = (
    "aioboto3",
    "aiobotocore",
    "aiosqlite",
    "asyncpg",
    "boto3",
    "botocore",
    "clickhouse_connect",
    "motor",
    "psycopg",
    "psycopg2",
    "pymongo",
    "qdrant_client",
    "redis",
    "sqlalchemy",
    "sqlite3",
)
# Classes whose objects are only data, so they may be created anywhere.
_DATA = {
    "enum.Enum",
    "enum.Flag",
    "enum.IntEnum",
    "enum.StrEnum",
    "pydantic.BaseModel",
    "typing.NamedTuple",
}
# Whole statements, so that a sentence about "select" and "from" is not one.
_SQL = re.compile(
    r"""
    (?: \s+ | --[^\n]*\n | /\*.*?\*/ )*
    (?: SELECT \s .+? \s FROM \s+ [\w."]+ (?: \s+ (?:AS\s+)? \w+ )?
            \s* (?: $ | [;,()] | \b(?:WHERE|JOIN|LEFT|INNER|CROSS|ORDER|GROUP|LIMIT
            |FOR|UNION|HAVING|OFFSET)\b )
      | INSERT \s+ INTO \s+ [\w."]+ \s* (?: \( | VALUES\b | SELECT\b )
      | UPDATE \s+ [\w."]+ (?: \s+ (?:AS\s+)? \w+ )? \s+ SET \s+ [\w"]+ \s* =
      | DELETE \s+ FROM \s+ [\w."]+ (?: \s+ \w+ )? \s+ (?: WHERE | USING ) \b
      | WITH \s+ (?:RECURSIVE\s+)? \w+ \s* (?: \([^)]*\) \s* )? AS \s* \(
    )
    """,
    re.VERBOSE | re.IGNORECASE | re.DOTALL,
)
# The reason is required: "# templum: ok" alone silences nothing.
_REVIEWED = re.compile(r"#\s*templum:\s*ok\b\W*\w")


def find_broken_rules(app: Code, everything: Code) -> Iterator[str]:
    for module in app.modules.values():
        yield from _find_wrong_imports(module, app)
        if not _is_private(module.name):
            yield from _find_sql(module, app)
        yield from _find_routers_in_loops(module)
        if f"{module.name}.".startswith(
            (f"{app.package}.setup.", f"{app.package}.api.")
        ):
            yield from _find_objects_in_arguments(module, everything)


def find_doubtful_places(app: Code) -> Iterator[str]:
    """What may be right, but often shows that the layers are mixed."""
    for module in app.modules.values():
        messages = {
            id(node)
            for found in module.classes.values()
            if _is_error(Class(f"{module.name}.{found.name}", module, found), app)
            for node in ast.walk(found)
        }
        for node in ast.walk(module.tree):
            match node:
                case ast.Call(
                    func=ast.Attribute(
                        value=ast.Call(func=ast.Name(id="super")), attr=method
                    )
                ) if not _is_reviewed(module, node):
                    if method == "__init__" and id(node) in messages:
                        continue  # An error gives its message so.
                    yield (
                        f"{module.place(node)}: super().{method}() wraps the inherited"
                        " method: does what is added belong to another layer, such as"
                        " the service that calls it?"
                    )


def _is_error(found: Class, code: Code) -> bool:
    """Whether a class is an exception, by a base that Python itself has."""
    for parent in code.get_family(found):
        if parent.node is None:
            continue
        for base in parent.node.bases:
            known = (
                getattr(builtins, base.id, None) if isinstance(base, ast.Name) else None
            )
            if isinstance(known, type) and issubclass(known, BaseException):
                return True
    return False


def _is_reviewed(module: Module, node: ast.expr) -> bool:
    lines = module.lines[node.lineno - 1 : node.end_lineno]
    return any(_REVIEWED.search(line) for line in lines)


def _find_wrong_imports(module: Module, app: Code) -> Iterator[str]:
    for node in ast.walk(module.tree):
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            found = read_import(node, module.name, module.is_package)
            targets = [full_name for _, full_name in found]
        else:
            continue
        for target in targets:
            # What a name is said to be, then what it is behind re-exports.
            for full_name in dict.fromkeys([target, app.find_origin(target)]):
                problem = _check_import(module.name, full_name, app)
                if problem is not None:
                    yield f"{module.place(node)}: {problem}"
                    break


def _check_import(importer: str, target: str, app: Code) -> str | None:
    owner = _get_private_owner(target, app)
    if owner is not None and not _is_in(importer, (owner,)):
        return f"{target} is private to {owner}"

    package, *inside = importer.split(".")[1:] or [""]
    if package not in ("services", "integrations"):
        return None
    if _is_in(target, tuple(f"{app.package}.{name}" for name in _WIRING)):
        return f"{package} do not know {target}: the setup passes what they need"
    impl_owner = _get_impl_owner(target, app)
    if impl_owner is not None and not _is_in(importer, (impl_owner,)):
        return (
            f"{target} is an implementation: take the interface from"
            f" {impl_owner}.base, the setup chooses the implementation"
        )
    services = f"{app.package}.services"
    if package == "integrations":
        if _is_in(target, (services,)):
            return (
                "an integration knows no service: it only translates, services decide"
            )
        return None

    # Any file of a service, whatever its name, except those of the router layer.
    is_router_layer = bool(_ROUTER_LAYER & set(inside))
    if not is_router_layer:
        if _is_in(target, _HTTP) and not _is_in(target, _NOT_HTTP):
            return "a service knows nothing about HTTP: move it to router.py"
        if _is_in(target, (services,)) and _ROUTER_LAYER & set(target.split(".")):
            return "a service does not use the router layer"
    if package == "services":
        subservice = _get_foreign_subservice(importer, target, app)
        if subservice is not None:
            main = subservice.rpartition(".")[0]
            return f"{subservice} is a part of {main}: go through {main}.service"
    if not _is_private(importer) and _is_in(target, _DRIVERS):
        driver = target.partition(".")[0]
        return f"only private modules of a service know {driver}"
    knows_errors = "exceptions" in target.split(".") and _is_in(target, (app.package,))
    is_repository = _is_private(importer) and inside[-1].endswith("_repository")
    if is_repository and knows_errors:
        return (
            "a repository does not know the errors of services: catch"
            " ItemAlreadyExists in the service and raise its error there"
        )
    return None


def _get_foreign_subservice(importer: str, target: str, app: Code) -> str | None:
    """The subservice of another service that ``target`` is the inside of."""
    parts = target.split(".")
    subservice = ".".join(parts[:4])
    module = app.modules.get(subservice)
    is_subservice = (
        len(parts) > 4
        and parts[:2] == [app.package, "services"]
        and module is not None
        and module.is_package
    )
    if not is_subservice or _is_in(importer, (".".join(parts[:3]),)):
        return None
    known = _KNOWN_OF_SUBSERVICE | _ROUTER_LAYER
    return None if parts[4] in known else subservice


def _get_impl_owner(target: str, app: Code) -> str | None:
    """The folder whose implementation ``target`` is, of those of the app."""
    parts = target.split(".")
    if parts[0] != app.package or "impl" not in parts:
        return None
    return ".".join(parts[: parts.index("impl")])


def _is_in(name: str, packages: tuple[str, ...]) -> bool:
    return any(f"{name}.".startswith(f"{package}.") for package in packages)


def _is_private(module: str) -> bool:
    return any(_is_private_name(part) for part in module.split("."))


def _is_private_name(name: str) -> bool:
    return name.startswith("_") and not name.endswith("__")


def _get_private_owner(target: str, app: Code) -> str | None:
    """The folder a private module or package of the app belongs to."""
    parts = target.split(".")
    if parts[0] != app.package:
        return None
    for index, part in enumerate(parts):
        if _is_private_name(part):
            owner = ".".join(parts[:index])
            module = app.modules.get(owner)
            # A private name inside a module is the matter of its readers.
            is_folder = module is None or module.is_package
            return owner if is_folder else None
    return None


def _find_sql(module: Module, app: Code) -> Iterator[str]:
    problem = "SQL belongs to a private _repository.py"
    for node in _get_texts(module.tree):
        if _is_sql(_read_text(node)):
            yield f"{module.place(node)}: {problem}"
    # However the text is made, only a connection can run it.
    if _is_in(module.name, (f"{app.package}.integrations",)):
        return  # Connections of other systems.
    for node in ast.walk(module.tree):
        match node:
            case ast.Call(func=ast.Attribute(attr="connection"), args=[], keywords=[]):
                yield f"{module.place(node)}: {problem}, so does a connection"
            case ast.withitem(
                context_expr=ast.Call(func=ast.Attribute(attr="transaction")) as call,
                optional_vars=ast.expr(),
            ):
                yield f"{module.place(call)}: {problem}, so does a connection"


def _is_sql(text: str) -> bool:
    found = _SQL.match(text)
    if found is None:
        return False
    # "Select items from the list" is a valid query and a sentence too, so
    # without capitals there has to be a sign that sentences do not have.
    is_shouted = re.search(r"\b(SELECT|INSERT|UPDATE|DELETE|WITH)\b", text) is not None
    return is_shouted or re.search(r"[*=]|\$\d", text) is not None


def _get_texts(node: ast.AST) -> Iterator[ast.expr]:
    """Whole texts, not the pieces they are put together from; no docstrings."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.Expr) and isinstance(child.value, ast.Constant):
            continue
        if isinstance(child, ast.expr) and _read_text(child):
            yield child
        else:
            yield from _get_texts(child)


def _read_text(node: ast.expr) -> str:
    match node:
        case ast.Constant(value=str(text)):
            return text
        case ast.JoinedStr(values=parts):
            return "".join(_read_text(part) or "x" for part in parts)
        case ast.BinOp(left=left, op=ast.Add(), right=right):
            texts = [_read_text(left), _read_text(right)]
            return "".join(text or "x" for text in texts) if any(texts) else ""
    return ""


def _find_routers_in_loops(module: Module) -> Iterator[str]:
    loops = (
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.ListComp,
        ast.SetComp,
        ast.DictComp,
        ast.GeneratorExp,
    )
    found = {
        module.place(node)
        for loop in ast.walk(module.tree)
        if isinstance(loop, loops)
        for node in ast.walk(loop)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "include_router"
    }
    for place in sorted(found):
        yield f"{place}: include routers one per line, no loop"


def _find_objects_in_arguments(module: Module, code: Code) -> Iterator[str]:
    """Parts of the app created inside another call."""
    found = {}
    for call in ast.walk(module.tree):
        if not isinstance(call, ast.Call):
            continue
        for argument in [*call.args, *(keyword.value for keyword in call.keywords)]:
            for node in ast.walk(argument):
                if isinstance(node, ast.Call):
                    part = code.find_class(node.func, module)
                    if part and part.node and not _is_data(part, code):
                        found[id(node)] = (module.place(node), part.node.name)
    for place, name in found.values():
        yield f"{place}: create {name} as a variable of its own, then pass it"


def _is_data(found: Class, code: Code) -> bool:
    for ancestor in code.get_family(found):
        if ancestor.full_name in _DATA:
            return True
        if ancestor.node is not None and any(
            "dataclass" in ast.unparse(decorator)
            for decorator in ancestor.node.decorator_list
        ):
            return True
    return False
