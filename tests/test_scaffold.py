import ast
from pathlib import Path

import pytest
from typer.testing import CliRunner

from templum.check import find_problems, find_warnings
from templum.cli import app
from templum.project import NotAProject, Project, read_project

runner = CliRunner()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "setup.py").write_text('"""Made by templum web."""')
    (tmp_path / "app" / "api.py").write_text('"""Made by templum web."""')
    return tmp_path


@pytest.fixture
def library(tmp_path: Path) -> Path:
    (tmp_path / "word_count").mkdir()
    (tmp_path / "pyproject.toml").write_text('[tool.templum]\npackage = "word_count"\n')
    return tmp_path


def _add(project: Path, *args: str) -> str:
    result = runner.invoke(app, ["add", *args, "--project", str(project)])
    assert result.exit_code == 0, result.output
    return result.output


def test_service(project: Path) -> None:
    output = _add(project, "service", "payer_category")

    folder = project / "app" / "services" / "payer_category"
    files = {file.name for file in folder.iterdir()}
    assert files == {
        "__init__.py",
        "exceptions.py",
        "router.py",
        "schemas.py",
        "service.py",
    }
    assert (
        "class PayerCategoryService(BaseService)" in (folder / "service.py").read_text()
    )
    assert 'prefix="/payer-categories"' in (folder / "router.py").read_text()
    assert "self.register(payer_category_service)" in output
    assert "api.include_router(payer_category_router)" in output


def test_service_without_a_router(project: Path) -> None:
    output = _add(project, "service", "payer", "--no-router")

    assert not (project / "app" / "services" / "payer" / "router.py").exists()
    assert "app/api.py" not in output


def test_part_of_a_service(project: Path) -> None:
    _add(project, "service", "payer")
    output = _add(project, "service", "payer/contract")

    folder = project / "app" / "services" / "payer" / "contract"
    router = (folder / "router.py").read_text()
    assert "from app.services.payer.contract.schemas import Contract" in router
    assert "provide(PayerService)" in router
    assert "service.contracts.get(contract_id)" in router
    assert "PayerService(..., contracts=contract_service)" in output
    assert "self.register" not in output
    assert find_problems(Project(project, "app")) == []


def test_part_of_a_missing_service_is_refused(project: Path) -> None:
    command = ["add", "service", "payer/contract", "--project", str(project)]

    assert runner.invoke(app, command).exit_code == 1
    assert not (project / "app" / "services").exists()


def test_integration(project: Path) -> None:
    output = _add(project, "integration", "payer_portal")

    folder = project / "app" / "integrations" / "payer_portal"
    files = {file.name for file in folder.iterdir()}
    assert files == {
        "__init__.py",
        "client.py",
        "config.py",
        "exceptions.py",
        "schemas.py",
    }
    client = (folder / "client.py").read_text()
    assert "class PayerPortalClient(BaseService)" in client
    assert "payer_portal_client = PayerPortalClient(config.PAYER_PORTAL)" in output


def test_every_file_starts_with_hints_and_keeps_the_rules(project: Path) -> None:
    _add(project, "service", "payer")
    _add(project, "integration", "payer_portal")

    for file in project.rglob("*.py"):
        if file.name != "__init__.py":
            assert ast.get_docstring(ast.parse(file.read_text())), file
    assert find_problems(Project(project, "app")) == []


def test_untouched_parts_are_warnings(project: Path) -> None:
    _add(project, "service", "payer")
    _add(project, "integration", "payer_portal")

    client, service = find_warnings(Project(project, "app"))

    assert client.startswith("app/integrations/payer_portal: added but not written")
    assert "no code in PayerPortalClient.send" in client
    assert service.startswith("app/services/payer: added but not written")
    assert "no code in PayerService.get, PayerService.create" in service
    assert "TODO left" in service


def test_written_part_is_not_reported(project: Path) -> None:
    _add(project, "service", "payer", "--no-router")
    folder = project / "app" / "services" / "payer"
    for file in folder.glob("*.py"):
        file.write_text(file.read_text().replace("TODO", ""))
    service = folder / "service.py"
    service.write_text(service.read_text().replace("raise NotImplementedError", "x", 1))

    [warning] = find_warnings(Project(project, "app"))
    assert warning == "app/services/payer: not finished: no code in PayerService.create"

    service.write_text(service.read_text().replace("raise NotImplementedError", "x"))
    assert find_warnings(Project(project, "app")) == []


def test_existing_service_is_not_overwritten(project: Path) -> None:
    _add(project, "service", "payer")
    file = project / "app" / "services" / "payer" / "service.py"
    file.write_text("# written by hand")

    result = runner.invoke(app, ["add", "service", "payer", "--project", str(project)])

    assert result.exit_code == 1
    assert file.read_text() == "# written by hand"


@pytest.mark.parametrize("name", ["Payer", "payer-portal", "../payer", "class", "1a"])
def test_wrong_name_is_refused(project: Path, name: str) -> None:
    result = runner.invoke(app, ["add", "integration", name, "--project", str(project)])

    assert result.exit_code == 1
    assert not (project / "app" / "integrations").exists()


def test_outside_of_a_project(tmp_path: Path) -> None:
    command = ["add", "service", "payer", "--project", str(tmp_path)]

    assert runner.invoke(app, command).exit_code == 2


def test_a_library_gets_its_parts_into_its_own_package(library: Path) -> None:
    service = _add(library, "service", "report")
    integration = _add(library, "integration", "mail_server")

    folder = library / "word_count" / "services" / "report"
    assert not (folder / "router.py").exists()  # It has no api.
    logic = (folder / "service.py").read_text()
    assert "from word_count.services.report.schemas import Report" in logic
    for output in [service, integration]:
        assert "The app that uses the library creates it" in output
        assert "app/" not in output
    for file in library.rglob("*.py"):
        assert "app/" not in file.read_text(), file
    project = read_project(library)
    assert find_problems(project) == []
    assert [warning.split(":")[0] for warning in find_warnings(project)] == [
        "word_count/integrations/mail_server",
        "word_count/services/report",
    ]


def test_the_rules_hold_in_a_library(library: Path) -> None:
    _add(library, "service", "report")
    _add(library, "service", "word")
    services = library / "word_count" / "services"
    (services / "word" / "_counting.py").write_text("LIMIT = 3")
    file = services / "report" / "service.py"
    file.write_text(
        "from word_count.services.word._counting import LIMIT\n"
        "from fastapi import HTTPException\n"
    )

    private, http = find_problems(read_project(library))

    assert "word_count.services.word._counting" in private
    assert "a service knows nothing about HTTP" in http


@pytest.mark.parametrize("settings", ["package = 1", 'package = "a-b"', "package = "])
def test_wrong_name_of_the_package_is_refused(tmp_path: Path, settings: str) -> None:
    (tmp_path / "pyproject.toml").write_text(f"[tool.templum]\n{settings}\n")

    with pytest.raises(NotAProject):
        read_project(tmp_path)
