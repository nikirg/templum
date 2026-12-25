"""The rules of ``templum check`` against code written in unusual ways."""

from pathlib import Path

import pytest

from templum.check import find_problems, find_warnings
from templum.project import Project

BASE: dict[str, str] = {
    "app/__init__.py": "",
    "app/config.py": "class Config: ...",
    "app/services/__init__.py": "",
    "app/services/payer/__init__.py": "",
    "app/services/payer/_repository.py": "class PayerRepository: ...",
    "app/services/payer/router.py": "visible_payer = 1",
    "app/services/claim/__init__.py": "",
}
STORAGE = "from pydantic import BaseModel, ConfigDict\nfrom templum.batteries.integrations.queues.impl.postgres import PostgresQueue\nfrom templum.batteries.integrations.repositories.impl.postgres import PostgresRepository\n"
SERVICE = "app/services/claim/service.py"
BROKEN: dict[str, dict[str, str]] = {
    "http in logic.py": {
        "app/services/claim/logic.py": "from fastapi import HTTPException"
    },
    "http in scheduled_tasks.py": {
        "app/services/claim/scheduled_tasks.py": "import fastapi"
    },
    "http in subfolder": {
        "app/services/claim/parts/calc.py": "from starlette.requests import Request"
    },
    "http import inside function": {
        SERVICE: "def f():\n    from fastapi import HTTPException"
    },
    "private via import as": {SERVICE: "import app.services.payer._repository as r"},
    "private relative": {SERVICE: "from ..payer._repository import PayerRepository"},
    "private re-exported by __init__": {
        "app/services/payer/__init__.py": "from app.services.payer._repository import PayerRepository",
        SERVICE: "from app.services.payer import PayerRepository",
    },
    "same name imported twice": {
        SERVICE: "def f():\n    from app.services.payer._repository import x\ndef g():\n    from os import x"
    },
    "config in package form": {SERVICE: "from app import config"},
    "sql lowercase": {SERVICE: 'q = "select * from claims where id = $1"'},
    "sql concatenated": {SERVICE: 'q = "SELECT * " + "FROM claims"'},
    "sql comment first": {SERVICE: 'q = """-- newest\nSELECT * FROM claims"""'},
    "sql run by a connection": {
        SERVICE: 'async def f(self):\n    async with self._pool.connection() as c:\n        await c.execute("TRUNCATE claims")'
    },
    "sql run in a transaction": {
        SERVICE: "async def f(self):\n    async with self._pool.transaction() as c:\n        await c.execute(q)"
    },
    "sql in f-string": {SERVICE: 'q = f"SELECT * FROM {t} WHERE id = 1"'},
    "http re-exported": {
        "app/http.py": "from fastapi import HTTPException",
        SERVICE: "from app.http import HTTPException",
    },
    "router loop comprehension": {"app/api.py": "[api.include_router(r) for r in rs]"},
    "router loop in helper": {
        "app/api.py": "def add(rs):\n    for r in rs:\n        api.include_router(r)"
    },
    "object in args, setup package": {
        "app/setup/__init__.py": "from app.services.claim.service import S\nx = f(S())",
        SERVICE: "class S: ...",
    },
    "object in args via module": {
        "app/setup.py": "from app.services.claim import service\nx = f(service.S())",
        SERVICE: "class S: ...",
    },
    "table twice, attribute form": {
        SERVICE: STORAGE
        + 'from templum.batteries.integrations.repositories.impl import postgres\nclass A(BaseModel): ...\nclass B(BaseModel):\n    model_config = ConfigDict(title="A")\na = postgres.PostgresRepository(p, A)\nb = PostgresRepository(p, B)'
    },
    "queue twice through a subclass": {
        SERVICE: STORAGE
        + "class A(BaseModel): ...\nclass Q[T: BaseModel](PostgresQueue[T]): ...\na = Q(p, A)\nb = PostgresQueue(p, A)"
    },
    "driver submodule": {
        SERVICE: "from asyncpg.exceptions import UniqueViolationError"
    },
    "other driver psycopg": {SERVICE: "import psycopg"},
    "star import": {SERVICE: "from fastapi import *"},
}
CORRECT: dict[str, dict[str, str]] = {
    "text like sql": {SERVICE: 'x = "SELECT a seat FROM the list below"'},
    "word update": {SERVICE: 'x = "UPDATE your profile, then SET a password"'},
    "transaction without a connection": {
        SERVICE: "async def f(self):\n    async with self._pool.transaction():\n        pass"
    },
    "button text": {
        SERVICE: 'x = "Delete from cart"\ny = "Select items from the list"\nz = "With love as (always)"'
    },
    "private helper of a public module": {
        SERVICE: "from app.services.payer.router import _x",
        "app/services/payer/router.py": "_x = 1",
        "app/services/claim/service.py": "",
        "app/services/claim/router.py": "from app.services.payer.router import _x",
    },
    "verifier": {
        "app/services/user/verifier.py": "from templum.runtime.http import BaseTokenVerifier, InvalidToken"
    },
    "own private": {
        "app/services/payer/service.py": "from app.services.payer._repository import PayerRepository"
    },
    "own private relative": {
        "app/services/payer/service.py": "from ._repository import PayerRepository"
    },
    "private from subfolder": {
        "app/services/payer/parts/x.py": "from app.services.payer._repository import PayerRepository"
    },
    "two models same name, no storage": {
        "app/a.py": STORAGE + "class A(BaseModel): ...",
        "app/b.py": STORAGE + "class A(BaseModel): ...",
    },
    "enum in args in setup": {
        "app/setup.py": 'from app.services.claim.schemas import Kind\nx = f(Kind("a"))',
        "app/services/claim/schemas.py": 'from enum import Enum\nclass Kind(Enum):\n    A = "a"',
    },
    "dataclass in args in setup": {
        "app/setup.py": "from app.services.claim.schemas import P\nx = f(P(1))",
        "app/services/claim/schemas.py": "from dataclasses import dataclass\n@dataclass\nclass P:\n    a: int",
    },
    "config in cli": {"app/cli/x.py": "from app.config import Config"},
    "future import": {SERVICE: "from __future__ import annotations"},
}
ODD: dict[str, dict[str, str | bytes]] = {
    "class inherits its namesake": {
        SERVICE: STORAGE
        + "from templum.batteries.services.users import User\nclass User(User): ...\nr = PostgresRepository(p, User)"
    },
    "import cycle of names": {
        "app/a.py": "from app.b import X",
        "app/b.py": "from app.a import X",
        SERVICE: STORAGE + "from app.a import X\nr = PostgresRepository(p, X)",
    },
    "cp1251 file": {
        SERVICE: '# coding: cp1251\nx = "\u043f\u0440\u0438\u0432\u0435\u0442"'.encode(
            "cp1251"
        )
    },
    "BOM": {SERVICE: b"\xef\xbb\xbfx = 1"},
    "null byte": {SERVICE: b"x = 1\x00"},
    "relative beyond top": {SERVICE: "from .....x import y"},
    "empty file": {SERVICE: ""},
    "one broken file hides others": {
        "app/bad.py": "def (:",
        "app/services/claim/logic2.py": "",
        SERVICE: "import asyncpg",
    },
}


def _write(project: Path, files: dict) -> None:
    for path, code in (BASE | files).items():
        file = project / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(code if isinstance(code, bytes) else code.encode())


@pytest.mark.parametrize("files", BROKEN.values(), ids=BROKEN)
def test_broken_rule_is_seen_however_it_is_written(
    tmp_path: Path, files: dict[str, str]
) -> None:
    _write(tmp_path, files)

    assert find_problems(Project(tmp_path, "app"))


@pytest.mark.parametrize("files", CORRECT.values(), ids=CORRECT)
def test_correct_code_is_not_reported(tmp_path: Path, files: dict[str, str]) -> None:
    _write(tmp_path, files)

    assert find_problems(Project(tmp_path, "app")) == []


@pytest.mark.parametrize("files", ODD.values(), ids=ODD)
def test_odd_file_does_not_stop_the_check(
    tmp_path: Path, files: dict[str, str | bytes]
) -> None:
    _write(tmp_path, files | {"app/integrations/portal/client.py": "import app.setup"})

    problems = find_problems(Project(tmp_path, "app"))

    find_warnings(Project(tmp_path, "app"))
    assert any("integrations do not know app.setup" in problem for problem in problems)
