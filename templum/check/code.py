"""The code of a package as syntax trees, nothing of it is run.

Rules never compare names as they are written: ``import x as y``, relative
imports, ``package.Name`` and names re-exported by another module all lead to
one full name here, such as ``app.services.payer._repository.PayerRepository``.
"""

import ast
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Module:
    name: str
    path: Path
    root: Path
    """The folder that holds the package."""
    is_package: bool
    tree: ast.Module
    lines: list[str]
    classes: dict[str, ast.ClassDef]
    imports: dict[str, str]
    """Full names by the names the module gives them."""

    def place(self, node: ast.expr | ast.stmt) -> str:
        return f"{self.path.relative_to(self.root)}:{node.lineno}"


@dataclass(frozen=True)
class Class:
    full_name: str
    module: Module | None = None
    """None for a class of a library: only its name is known."""
    node: ast.ClassDef | None = None


@dataclass
class Code:
    package: str
    """The name of the whole package: ``app``, or the name of a library."""
    modules: dict[str, Module]
    unreadable: list[str]
    """One line per file that is not valid Python."""

    def find_origin(self, full_name: str) -> str:
        """Where a name is really from, through the modules that import it."""
        seen = set()
        while full_name not in seen:
            seen.add(full_name)
            source, _, name = full_name.rpartition(".")
            module = self.modules.get(source)
            if module is None or name in module.classes or name not in module.imports:
                break
            full_name = module.imports[name]
        return full_name

    def find_class(
        self, expression: ast.expr, module: Module, within: ast.ClassDef | None = None
    ) -> Class | None:
        """The class an expression names; ``within`` is the class whose base
        it is: ``class User(User)`` inherits the imported one."""
        if isinstance(expression, ast.Subscript):
            expression = expression.value
        full_name = self._get_full_name(expression, module, within)
        if full_name is None:
            return None
        full_name = self.find_origin(full_name)
        source, _, name = full_name.rpartition(".")
        owner = self.modules.get(source)
        if owner is None or name not in owner.classes:
            return Class(full_name)
        return Class(full_name, owner, owner.classes[name])

    def get_family(self, found: Class) -> Iterator[Class]:
        """The class and everything it inherits; of two bases the last one
        first, as pydantic merges their configs."""
        seen = set()
        waiting = [found]
        while waiting:
            current = waiting.pop()
            if current.full_name in seen:
                continue
            seen.add(current.full_name)
            yield current
            if current.module is None or current.node is None:
                continue
            for base in current.node.bases:
                parent = self.find_class(base, current.module, current.node)
                if parent is not None:
                    waiting.append(parent)

    def _get_full_name(
        self, expression: ast.expr, module: Module, within: ast.ClassDef | None
    ) -> str | None:
        match expression:
            case ast.Name(id=name):
                own = module.classes.get(name)
                if own is not None and own is not within:
                    return f"{module.name}.{name}"
                return module.imports.get(name)
            case ast.Attribute(value=value, attr=name):
                owner = self._get_full_name(value, module, within)
                return None if owner is None else f"{owner}.{name}"
        return None


def read_package(folder: Path, package: str) -> Code:
    code = Code(package=package, modules={}, unreadable=[])
    for path in sorted(folder.rglob("*.py")):
        inside = path.relative_to(folder)
        if package == "templum" and "templates" in inside.parts:
            continue  # Files of generated projects.
        parts = [package, *inside.with_suffix("").parts]
        is_package = parts[-1] == "__init__"
        name = ".".join(parts[:-1] if is_package else parts)
        try:
            # Reads the encoding a file declares, as Python itself does.
            with tokenize.open(path) as file:
                text = file.read()
            tree = ast.parse(text, str(path))
        except (SyntaxError, UnicodeDecodeError, ValueError) as error:
            line = getattr(error, "lineno", None) or 1
            place = f"{path.relative_to(folder.parent)}:{line}"
            code.unreadable.append(f"{place}: not valid Python: {error}")
            continue
        code.modules[name] = Module(
            name=name,
            path=path,
            root=folder.parent,
            is_package=is_package,
            tree=tree,
            lines=text.splitlines(),
            classes={
                node.name: node
                for node in ast.walk(tree)
                if isinstance(node, ast.ClassDef)
            },
            imports={
                local: full_name
                for node in ast.walk(tree)
                for local, full_name in read_import(node, name, is_package)
            },
        )
    return code


def read_import(
    node: ast.AST, module: str, is_package: bool
) -> Iterator[tuple[str, str]]:
    """The names an import gives and what each is; nothing for other nodes."""
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.asname:
                yield alias.asname, alias.name
            else:
                # `import a.b` gives the name `a`.
                top = alias.name.partition(".")[0]
                yield top, top
    elif isinstance(node, ast.ImportFrom):
        source = node.module or ""
        if node.level:
            package = module.split(".") if is_package else module.split(".")[:-1]
            base = package[: len(package) - node.level + 1]
            source = ".".join([*base, source] if source else base)
        for alias in node.names:
            yield alias.asname or alias.name, f"{source}.{alias.name}"
