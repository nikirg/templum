"""Batteries depend on contracts; what they are kept in is chosen in the setup."""

import ast
from pathlib import Path

import templum

_BATTERIES = Path(templum.__file__).parent / "batteries"
_STORAGES = {"clickhouse", "postgres", "qdrant", "redis", "s3"}
_DRIVERS = {"asyncpg", "boto3", "clickhouse_connect", "qdrant_client", "redis"}


def test_only_modules_named_after_a_storage_know_it() -> None:
    wrong = []
    for path in _BATTERIES.rglob("*.py"):
        place = path.relative_to(_BATTERIES)
        if _STORAGES & {*place.parts, path.stem}:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                parts = name.split(".")
                is_battery = parts[:2] == ["templum", "batteries"]
                is_storage = is_battery and bool(_STORAGES & set(parts))
                if parts[0] in _DRIVERS or is_storage or "impl" in parts:
                    wrong.append(f"{place}:{node.lineno}: {name}")
    assert wrong == []
