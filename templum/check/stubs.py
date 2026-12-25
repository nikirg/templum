"""Services and integrations that were added but not written yet."""

import ast
import re
from collections import defaultdict
from collections.abc import Iterator

from templum.check.code import Code, Module

_TODO = re.compile(r"\bTODO\b")


def find_stubs(app: Code) -> Iterator[str]:
    """One line per service or integration, however much of it is missing."""
    parts: dict[str, list[Module]] = defaultdict(list)
    for name, module in app.modules.items():
        match name.split("."):
            case [root, "services" | "integrations" as package, part, *_]:
                parts[f"{root}/{package}/{part}"].append(module)
    for folder, modules in parts.items():
        methods = [method for module in modules for method in _get_methods(module)]
        stubs = [name for name, node in methods if _is_stub(node)]
        todos = sum(
            bool(_TODO.search(line)) for module in modules for line in module.lines
        )
        missing = []
        if stubs:
            missing.append(f"no code in {', '.join(stubs)}")
        if todos:
            missing.append(f"TODO left: {todos}")
        if not missing:
            continue
        is_untouched = len(stubs) == len(methods) > 0
        state = "added but not written" if is_untouched else "not finished"
        yield f"{folder}: {state}: {'; '.join(missing)}"


def _get_methods(
    module: Module,
) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    for owner in module.classes.values():
        for node in owner.body:
            if (
                isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                and node.name != "__init__"
                and not _is_abstract(node)
            ):
                yield f"{owner.name}.{node.name}", node


def _is_abstract(method: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(
        ast.unparse(decorator).endswith("abstractmethod")
        for decorator in method.decorator_list
    )


def _is_stub(method: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    body = method.body[1:] if ast.get_docstring(method) else method.body
    match body:
        case [
            ast.Raise(
                exc=ast.Name(id="NotImplementedError")
                | ast.Call(func=ast.Name(id="NotImplementedError"))
            )
        ]:
            return True
    return False
