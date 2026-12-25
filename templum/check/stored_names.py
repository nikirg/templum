"""Names used twice: tables, queues and Redis prefixes are named after models."""

import ast
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from templum.check.code import Class, Code, Module
from templum.runtime.stored_name import name_from_title

# What the name of a model names in each storage. Two repositories of one
# model are fine, they share its table or collection; two queues or stores would mix.
_STORAGES = {
    "PostgresRepository": "table",
    "ClickHouseRepository": "ClickHouse table",
    "QdrantRepository": "Qdrant collection",
    "PostgresQueue": "queue",
    "RedisKeyValueStore": "Redis prefix",
}

_SHARED = {"table", "ClickHouse table", "Qdrant collection"}
_TASK = "templum.batteries.services.tasks.schemas.Task"


@dataclass(frozen=True)
class _Storage:
    kind: str
    model: str
    name: str
    owner: str | None
    """The class of the storage, None for one created without a class."""
    place: str


def find_shared_names(app: Code, everything: Code) -> Iterator[str]:
    storages = [
        storage
        for module in app.modules.values()
        for storage in _find_storages(module, everything)
    ]
    # Repositories of batteries the project uses, such as PostgresUserRepository.
    used = {
        everything.find_origin(full_name)
        for module in app.modules.values()
        for full_name in module.imports.values()
    }
    storages += [
        storage
        for name, module in everything.modules.items()
        if name.startswith("templum.batteries.")
        for storage in _find_storages(module, everything)
        if storage.owner in used
    ]
    by_name: dict[tuple[str, str], list[_Storage]] = defaultdict(list)
    for storage in storages:
        by_name[storage.kind, storage.name].append(storage)
    for (kind, name), (first, *others) in by_name.items():
        for other in others:
            if kind in _SHARED and other.model == first.model:
                continue
            yield (
                f"{first.place}: {kind} `{name}` of {_short(first.model)} is also used"
                f" by {_short(other.model)} at {other.place}; use another model or"
                " give one a title: model_config = ConfigDict(title=...)"
            )


def _short(full_name: str) -> str:
    return full_name.rpartition(".")[2]


def _find_storages(module: Module, code: Code) -> Iterator[_Storage]:
    """``class X(PostgresRepository[Model])``, ``PostgresRepository(pool, Model)``
    and the same with a class of the project that inherits a storage."""
    for node in ast.walk(module.tree):
        owner = None
        if isinstance(node, ast.ClassDef):
            owner = f"{module.name}.{node.name}"
            found = [
                (base.value, base.slice)
                for base in node.bases
                if isinstance(base, ast.Subscript)
            ]
        elif isinstance(node, ast.Call):
            models = node.args[1:2] + [
                keyword.value for keyword in node.keywords if keyword.arg == "model"
            ]
            found = [(node.func, model) for model in models]
        else:
            continue
        for storage, model_name in found:
            kind = _get_kind(storage, module, code)
            # Task[IndexDocument] is named after its body.
            suffix = ""
            if isinstance(model_name, ast.Subscript):
                task = code.find_class(model_name.value, module)
                if task is None or task.full_name != _TASK:
                    continue
                model_name, suffix = model_name.slice, "Task"
            model = code.find_class(model_name, module)
            if kind is None or model is None or model.node is None:
                continue
            title = _get_title(model, code)
            if title is not None:
                title += suffix
                yield _Storage(
                    kind=kind,
                    model=model.full_name + suffix,
                    name=name_from_title(title),
                    owner=owner,
                    place=module.place(node),
                )


def _get_kind(expression: ast.expr, module: Module, code: Code) -> str | None:
    storage = code.find_class(expression, module)
    if storage is None:
        return None
    for ancestor in code.get_family(storage):
        source, _, name = ancestor.full_name.rpartition(".")
        if source.startswith("templum.") and name in _STORAGES:
            return _STORAGES[name]
    return None


def _get_title(model: Class, code: Code) -> str | None:
    """None when the title is computed, so it is not known without running."""
    for ancestor in code.get_family(model):
        value = None if ancestor.node is None else _find_title(ancestor.node)
        if value is not None:
            match value:
                case ast.Constant(value=str(title)):
                    return title
            return None
    return _short(model.full_name)


def _find_title(model: ast.ClassDef) -> ast.expr | None:
    """``title`` of the class itself: a keyword of it or of its config."""
    for keyword in model.keywords:
        if keyword.arg == "title":
            return keyword.value
    for statement in model.body:
        match statement:
            case (
                ast.Assign(targets=[ast.Name(id="model_config")], value=config)
                | ast.AnnAssign(target=ast.Name(id="model_config"), value=config)
            ):
                if isinstance(config, ast.Call):
                    for keyword in config.keywords:
                        if keyword.arg == "title":
                            return keyword.value
                if isinstance(config, ast.Dict):
                    for key, value in zip(config.keys, config.values, strict=True):
                        if isinstance(key, ast.Constant) and key.value == "title":
                            return value
    return None
