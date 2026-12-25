"""What each extra brings, as if only it were installed: the packages of the
others are hidden from the imports."""

import json
import subprocess
import sys
from importlib.metadata import packages_distributions, requires

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

_CONNECTIONS = "templum.batteries.integrations.connections"
_INTEGRATIONS = "templum.batteries.integrations"
_HEALTH = "templum.batteries.services.health.impl"
_BATTERIES = {
    "postgres": [
        f"{_CONNECTIONS}.postgres",
        f"{_INTEGRATIONS}.repositories.impl.postgres",
        f"{_INTEGRATIONS}.queues.impl.postgres",
        f"{_HEALTH}.postgres",
        "templum.batteries.services.users.repositories.impl.postgres",
        "templum.batteries.services.scheduler.repositories.impl.postgres",
    ],
    "redis": [
        f"{_CONNECTIONS}.redis",
        f"{_INTEGRATIONS}.key_value.impl.redis",
        f"{_INTEGRATIONS}.locks.impl.redis",
        f"{_HEALTH}.redis",
    ],
    "qdrant": [
        f"{_CONNECTIONS}.qdrant",
        f"{_INTEGRATIONS}.vector_repositories.impl.qdrant",
        f"{_HEALTH}.qdrant",
    ],
    "clickhouse": [
        f"{_CONNECTIONS}.clickhouse",
        f"{_INTEGRATIONS}.analytics_repositories.impl.clickhouse",
        f"{_HEALTH}.clickhouse",
    ],
    "s3": [f"{_CONNECTIONS}.s3", f"{_INTEGRATIONS}.object_storage.impl.s3"],
    "web": ["templum.runtime.http", "templum.batteries.services.users.router"],
    "web,jwt": [f"{_INTEGRATIONS}.jwt"],
}

_SCRIPT = """
import importlib, json, pkgutil, sys

hidden = set(json.loads(sys.argv[1]))

class Hider:
    def find_spec(self, name, path=None, target=None):
        if name in hidden:
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)

sys.meta_path.insert(0, Hider())
modules = json.loads(sys.argv[2])
if not modules:
    import templum
    found = pkgutil.walk_packages(templum.__path__, "templum.", onerror=lambda _: None)
    modules = [m.name for m in found if not m.name.startswith("templum.templates")]
errors = {}
for module in modules:
    try:
        importlib.import_module(module)
    except Exception as error:
        errors[module] = f"{type(error).__name__}: {error}"
print(json.dumps(errors))
"""


def _import(extras: str, *modules: str) -> dict[str, str]:
    """The errors of importing these modules, or all of templum, by module."""
    installed = _get_installed(extras)
    hidden = [
        package
        for package, names in packages_distributions().items()
        if not installed & {canonicalize_name(name) for name in names}
    ]
    ran = subprocess.run(
        [sys.executable, "-c", _SCRIPT, json.dumps(hidden), json.dumps(modules)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout)


def _get_installed(extras: str) -> set[str]:
    """What ``uv add 'templum[extras]'`` brings, templum among it."""
    seen: set[tuple[str, str]] = set()
    asked = [("templum", extra) for extra in ("", *filter(None, extras.split(",")))]
    while asked:
        name, extra = asked.pop()
        if (name, extra) in seen:
            continue
        seen.add((name, extra))
        for line in requires(name) or []:
            needed = Requirement(line)
            if needed.marker is None or needed.marker.evaluate({"extra": extra}):
                needed_name = canonicalize_name(needed.name)
                asked += [(needed_name, one) for one in ("", *needed.extras)]
    return {name for name, _ in seen}


def test_without_extras_only_what_needs_one_is_missing_and_says_which() -> None:
    errors = _import("")

    unclear = {m: e for m, e in errors.items() if "uv add 'templum[" not in e}
    assert unclear == {}
    # A shared module that has come to need a driver would be here.
    needing = {"clickhouse", "http", "jwt", "postgres", "qdrant", "redis", "s3"}
    needing |= {"cookie", "router", "verifier"}
    assert {m for m in errors if not needing & set(m.split("."))} == set()
    assert errors[f"{_CONNECTIONS}.qdrant"] == (
        "ModuleNotFoundError: No module named 'qdrant_client': uv add 'templum[qdrant]'"
    )


@pytest.mark.parametrize("extras", _BATTERIES)
def test_an_extra_is_enough_for_its_batteries(extras: str) -> None:
    assert _import(extras, *_BATTERIES[extras]) == {}
