from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from templum.check import find_problems, find_warnings
from templum.cli import app
from templum.project import Project

IMPORTS = """
from pydantic import BaseModel, ConfigDict
from templum.batteries.integrations.queues.impl.postgres import PostgresQueue
from templum.batteries.integrations.repositories.impl.postgres import PostgresRepository
from templum.batteries.integrations.key_value.impl.redis import RedisKeyValueStore
from templum.batteries.services.users.repositories.impl.postgres import PostgresUserRepository
"""


def _write(project: Path, **modules: str) -> None:
    (project / "app").mkdir(exist_ok=True)
    for name, code in modules.items():
        (project / "app" / f"{name}.py").write_text(IMPORTS + code)


def _write_file(project: Path, path: str, code: str) -> None:
    file = project / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(code)


def test_two_models_with_one_title_in_one_storage(tmp_path: Path) -> None:
    _write(
        tmp_path,
        payer="class Payer(BaseModel): ...",
        company="""
class Company(BaseModel):
    model_config = ConfigDict(title="Payer")

class CompanyRepository(PostgresRepository[Company]): ...
""",
        service="""
from app.payer import Payer
repository = PostgresRepository(pool, Payer)
""",
    )

    [problem] = find_problems(Project(tmp_path, "app"))

    assert "table `payers`" in problem
    assert "app/company.py:11" in problem
    assert "app/service.py:9" in problem


def test_two_queues_or_stores_of_one_model(tmp_path: Path) -> None:
    _write(
        tmp_path,
        schemas="class Work(BaseModel): ...",
        first="""
from app.schemas import Work
queue = PostgresQueue(pool, Work)
cache = RedisKeyValueStore(redis, Work)
""",
        second="""
from app import schemas
queue = PostgresQueue(pool, schemas.Work)
class Cache(RedisKeyValueStore[schemas.Work]): ...
""",
    )

    problems = find_problems(Project(tmp_path, "app"))

    assert len(problems) == 2
    assert any("queue `works`" in problem for problem in problems)
    assert any("Redis prefix `works`" in problem for problem in problems)


def test_tasks_are_named_after_their_body(tmp_path: Path) -> None:
    _write(
        tmp_path,
        bodies="""
class IndexDocument(BaseModel): ...
class SendReport(BaseModel): ...
""",
        first="""
from app.bodies import IndexDocument, SendReport
from templum.batteries.services.tasks import Task
index = PostgresQueue(pool, Task[IndexDocument])
send = PostgresQueue(pool, Task[SendReport])
index_repository = PostgresRepository(pool, Task[IndexDocument])
""",
        second="""
from app.bodies import IndexDocument
from templum.batteries.services.tasks import Task
class IndexQueue(PostgresQueue[Task[IndexDocument]]): ...
class IndexDocumentTask(BaseModel): ...
repository = PostgresRepository(pool, IndexDocumentTask)
""",
    )

    problems = find_problems(Project(tmp_path, "app"))

    assert len(problems) == 2
    assert any("queue `index_document_tasks`" in problem for problem in problems)
    assert any("table `index_document_tasks`" in problem for problem in problems)


def test_table_of_a_battery_the_project_uses(tmp_path: Path) -> None:
    _write(
        tmp_path,
        service="""
from templum.batteries.services import users
from templum.batteries.services.users.repositories.impl.postgres import PostgresUserTokenRepository
class User(BaseModel): ...
class UserToken(BaseModel): ...
repository = PostgresRepository(pool, User)
token_repository = PostgresRepository(pool, UserToken)
user_repository = PostgresUserRepository(pool, users.User)
""",
    )

    problems = find_problems(Project(tmp_path, "app"))

    assert len(problems) == 2
    assert any("table `users`" in problem for problem in problems)
    # Created inside the battery, whose repository the project uses.
    assert any("table `user_tokens`" in problem for problem in problems)


def test_what_is_not_a_problem(tmp_path: Path) -> None:
    _write(
        tmp_path,
        service="""
class Payer(BaseModel): ...
class PayerCard(BaseModel):
    model_config = ConfigDict(title="Payer")
class PayerRepository(PostgresRepository[Payer]): ...
again = PostgresRepository(pool, Payer)
queue = PostgresQueue(pool, Payer)
cache = RedisKeyValueStore(redis, Payer)
""",
    )

    assert find_problems(Project(tmp_path, "app")) == []


@pytest.mark.parametrize(
    ("path", "code", "problem"),
    [
        (
            "app/services/claim/service.py",
            "from app.services.payer._repository import PayerRepository",
            "private to app.services.payer",
        ),
        (
            "app/services/claim/service.py",
            "from app.services.payer import _repository",
            "private to app.services.payer",
        ),
        (
            "app/services/claim/service.py",
            "from app.services.payer.contract.service import ContractService",
            "app.services.payer.contract is a part of app.services.payer",
        ),
        (
            "app/services/claim/line/router.py",
            "from app.services.payer.contract import service",
            "go through app.services.payer.service",
        ),
        (
            "app/services/claim/service.py",
            "from fastapi import HTTPException",
            "nothing about HTTP",
        ),
        (
            "app/services/claim/_repository.py",
            "import starlette.requests",
            "nothing about HTTP",
        ),
        (
            "app/services/claim/service.py",
            "from ..payer.router import visible_payer",
            "does not use the router layer",
        ),
        (
            "app/services/claim/_repository.py",
            "from app.services.claim.exceptions import ClaimNumberTaken",
            "does not know the errors of services",
        ),
        (
            "app/services/claim/service.py",
            "import asyncpg",
            "only private modules of a service know asyncpg",
        ),
        (
            "app/services/claim/service.py",
            "from qdrant_client.models import Filter",
            "only private modules of a service know qdrant_client",
        ),
        (
            "app/services/claim/service.py",
            "import clickhouse_connect",
            "only private modules of a service know clickhouse_connect",
        ),
        (
            "app/services/claim/_word_repository.py",
            "from app.services.claim.exceptions import ClaimNumberTaken",
            "does not know the errors of services",
        ),
        (
            "app/services/claim/service.py",
            "from app.config import Config",
            "do not know app.config",
        ),
        (
            "app/integrations/portal/client.py",
            "from app.services.claim.schemas import Claim",
            "an integration knows no service",
        ),
        (
            "app/services/claim/service.py",
            "from app.integrations.portal.impl.web import WebPortal",
            "take the interface from app.integrations.portal.base",
        ),
        (
            "app/integrations/mail/client.py",
            "from app.integrations.portal.impl.web import WebPortal",
            "take the interface from app.integrations.portal.base",
        ),
        (
            "app/integrations/portal/client.py",
            "from app.setup import AppSetup",
            "do not know app.setup",
        ),
        (
            "app/services/claim/service.py",
            "x = f\"SELECT * FROM claims WHERE id = '{id}'\"",
            "SQL belongs to",
        ),
        (
            "app/api.py",
            "for router in routers:\n    api.include_router(router)",
            "no loop",
        ),
        (
            "app/setup.py",
            """
from templum.batteries.services.health import HealthChecks
from templum.batteries.services.health.impl.postgres import PostgresHealthCheck
checks = HealthChecks([PostgresHealthCheck(pool)])
""",
            "create PostgresHealthCheck as a variable",
        ),
        (
            "app/api.py",
            """
from app.setup import AppSetup
api = FastAPI(lifespan=AppSetup(config).lifespan)
""",
            "create AppSetup as a variable",
        ),
    ],
)
def test_broken_rule(tmp_path: Path, path: str, code: str, problem: str) -> None:
    _write_file(tmp_path, "app/setup.py", "class AppSetup: ...")
    _write_file(tmp_path, "app/services/payer/contract/__init__.py", "")
    _write_file(tmp_path, path, f"class AppSetup: ...\n{code}")

    [found] = find_problems(Project(tmp_path, "app"))

    assert found.startswith(f"{path}:")
    assert problem in found


def test_kept_rules(tmp_path: Path) -> None:
    files = {
        "app/services/user/schemas.py": (
            "from pydantic import BaseModel\nclass Claims(BaseModel): ..."
        ),
        "app/services/user/verifier.py": (
            "from templum.runtime.http import BaseTokenVerifier"
        ),
        "app/services/claim/_repository.py": 'x = "SELECT * FROM claims"',
        "app/services/claim/service.py": (
            '"""SELECT * FROM claims is in the repository."""\n'
            "from app.services.claim._repository import ClaimRepository\n"
            "from app.services.payer.service import PayerService\n"
            "from app.services.payer.contract.schemas import Contract\n"
            "from app.services.payer.contract.exceptions import ContractOver\n"
            'text = "UPDATE the claim"'
        ),
        "app/integrations/portal/registry.py": (
            "from app.integrations.portal.impl.web import WebPortal"
        ),
        "app/integrations/portal/impl/web.py": (
            "from app.integrations.portal.impl.session import Session"
        ),
        "app/services/payer/contract/__init__.py": "",
        "app/services/payer/contract/service.py": (
            "from app.services.payer._records import PayerRecords"
        ),
        "app/services/payer/service.py": (
            "from app.services.payer.contract.service import ContractService"
        ),
        "app/services/claim/router.py": (
            "from fastapi import APIRouter\n"
            "from app.services.payer.router import visible_payer"
        ),
        "app/setup.py": (
            "from app.integrations.portal.impl.web import WebPortal\n"
            "from datetime import timedelta\n"
            "from templum.runtime.http import StaticTokenVerifier\n"
            "from app.config import Config\n"
            "from app.services.user.schemas import Claims\n"
            "verifier = StaticTokenVerifier(token, Claims(), timedelta(days=1))"
        ),
    }
    for path, code in files.items():
        _write_file(tmp_path, path, code)

    assert find_problems(Project(tmp_path, "app")) == []


def test_error_may_give_its_message_through_super(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "app/services/claim/exceptions.py",
        """
class ClaimError(Exception): ...


class ClaimNotFound(ClaimError):
    def __init__(self, claim_id):
        super().__init__(f"no claim {claim_id}")


class ClaimList(list):
    def __init__(self, items):
        super().__init__(items)
""",
    )

    [warning] = find_warnings(Project(tmp_path, "app"))
    assert warning.startswith("app/services/claim/exceptions.py:12: super().__init__()")


def test_super_call_is_a_warning_that_fails_nothing(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "app/services/claim/_repository.py",
        """
class ClaimRepository(Base):
    async def create(self, item):
        await super().create(item)
""",
    )

    [warning] = find_warnings(Project(tmp_path, "app"))
    assert warning.startswith("app/services/claim/_repository.py:4: super().create()")
    assert find_problems(Project(tmp_path, "app")) == []

    with patch("templum.cli.subprocess.run") as run:
        run.return_value = MagicMock(returncode=0)
        result = CliRunner().invoke(app, ["check", str(tmp_path)])
    assert result.exit_code == 0
    assert "warning: app/services/claim/_repository.py:4" in result.output
    assert "All checks passed" not in result.output


@pytest.mark.parametrize(
    ("call", "is_silent"),
    [
        ("super().create(item)  # templum: ok, the parent writes the history", True),
        ("super().create(\n    item\n)  # templum: ok, the parent counts", True),
        ("super().create(item)  # templum: ok", False),
        ("super().create(item)  # the parent writes the history", False),
    ],
)
def test_reviewed_warning_needs_a_reason(
    tmp_path: Path, call: str, is_silent: bool
) -> None:
    _write_file(tmp_path, "app/service.py", call)

    assert (find_warnings(Project(tmp_path, "app")) == []) == is_silent


def test_abstract_method_is_not_a_stub(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "app/integrations/portal/base.py",
        """
class BasePortalClient(ABC):
    @abstractmethod
    async def send(self) -> None:
        raise NotImplementedError
""",
    )

    assert find_warnings(Project(tmp_path, "app")) == []


def test_comment_does_not_silence_an_error(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "app/services/claim/service.py",
        "import asyncpg  # templum: ok, no time",
    )

    assert len(find_problems(Project(tmp_path, "app"))) == 1


def test_command_runs_every_check(tmp_path: Path) -> None:
    runner = CliRunner()
    assert runner.invoke(app, ["check", str(tmp_path)]).exit_code == 2
    _write(tmp_path, service="class Payer(BaseModel): ...")

    with patch("templum.cli.subprocess.run") as run:
        run.return_value = MagicMock(returncode=0)
        assert runner.invoke(app, ["check", str(tmp_path)]).exit_code == 0
        assert [call.args[0] for call in run.call_args_list] == [
            ["uvx", "ruff", "check", "--fix"],
            ["uvx", "ty", "check", "--fix"],
            ["uvx", "ruff", "format"],
        ]

        run.reset_mock()
        assert runner.invoke(app, ["check", "--no-fix", str(tmp_path)]).exit_code == 0
        assert [call.args[0] for call in run.call_args_list] == [
            ["uvx", "ruff", "check"],
            ["uvx", "ty", "check"],
            ["uvx", "ruff", "format", "--check"],
        ]

        _write(tmp_path, api="for r in routers:\n    api.include_router(r)")
        result = runner.invoke(app, ["check", str(tmp_path)])
        assert result.exit_code == 1
        assert "no loop" in result.output

        _write(tmp_path, api="def broken(:")
        assert runner.invoke(app, ["check", str(tmp_path)]).exit_code == 1

        _write(tmp_path, api="")
        run.return_value = MagicMock(returncode=1)
        assert runner.invoke(app, ["check", str(tmp_path)]).exit_code == 1
