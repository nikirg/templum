import subprocess
import tomllib
from importlib.metadata import version
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest
from typer.testing import CliRunner

from templum import cli
from templum.cli import _CLI_DEPS, _WEB_DEPS, _WEB_DEV_DEPS, app

runner = CliRunner()

_BARE_PYPROJECT = """\
[project]
name = "{name}"
version = "0.1.0"
requires-python = ">=3.13"
dependencies = []
"""


def _fake_uv_init(cmd: list[str], **_: object) -> MagicMock:
    target = Path(cmd[-1])
    target.mkdir(parents=True, exist_ok=True)
    (target / "pyproject.toml").write_text(_BARE_PYPROJECT.format(name=target.name))
    return MagicMock(returncode=0)


def _make_side_effect(tmp_path: Path):
    def side_effect(cmd: list[str], **kwargs: object) -> MagicMock:
        if "init" in cmd:
            return _fake_uv_init(cmd, **kwargs)
        return MagicMock(returncode=0)

    return side_effect


# --- cli ---


def test_cli_creates_scaffold(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        result = runner.invoke(app, ["cli", "my-tool", "--output-dir", str(tmp_path)])

    assert result.exit_code == 0, result.output

    project = tmp_path / "my-tool"
    expected = [
        "pyproject.toml",
        ".gitignore",
        "app/__init__.py",
        "app/config.py",
        "app/setup.py",
        "app/services/__init__.py",
        "tests/test_cli.py",
        "app/cli/__init__.py",
        "app/cli/main.py",
        "app/cli/hello.py",
        "CLAUDE.md",
    ]
    for rel in expected:
        assert (project / rel).exists(), f"Missing: {rel}"

    for rel in ["Dockerfile", "app/api.py"]:
        assert not (project / rel).exists(), f"Copied: {rel}"


def test_cli_renders_project_name(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        runner.invoke(app, ["cli", "my-tool", "--output-dir", str(tmp_path)])

    config = (tmp_path / "my-tool" / "app" / "config.py").read_text()
    assert '"my-tool"' in config


def test_cli_renders_project_name_in_claude_md(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        runner.invoke(app, ["cli", "my-tool", "--output-dir", str(tmp_path)])

    claude_md = (tmp_path / "my-tool" / "CLAUDE.md").read_text()
    assert "uv run my-tool --help" in claude_md
    assert "{{" not in claude_md
    assert "FastAPI" not in claude_md


def test_cli_passes_python_version_to_uv_init(tmp_path: Path) -> None:
    with patch(
        "templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)
    ) as mock_run:
        runner.invoke(
            app, ["cli", "my-tool", "--output-dir", str(tmp_path), "--python", "3.12"]
        )

    init_call = next(c for c in mock_run.call_args_list if "init" in c.args[0])
    assert init_call.args[0] == [
        "uv",
        "init",
        "--bare",
        "--no-workspace",
        "--python",
        ">=3.12",
        str(tmp_path / "my-tool"),
    ]


def test_cli_calls_uv_add_with_correct_deps(tmp_path: Path) -> None:
    with patch(
        "templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)
    ) as mock_run:
        runner.invoke(app, ["cli", "my-tool", "--output-dir", str(tmp_path)])

    add_call = next(c for c in mock_run.call_args_list if "add" in c.args[0])
    assert add_call == call(
        ["uv", "add", *_CLI_DEPS], check=True, cwd=tmp_path / "my-tool"
    )


def test_cli_adds_scripts_entry(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        runner.invoke(app, ["cli", "my-tool", "--output-dir", str(tmp_path)])

    pyproject = (tmp_path / "my-tool" / "pyproject.toml").read_text()
    assert "[project.scripts]" in pyproject
    assert 'my-tool = "app.cli.main:main"' in pyproject


def test_cli_fails_if_exists(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        runner.invoke(app, ["cli", "proj", "--output-dir", str(tmp_path)])
        result = runner.invoke(app, ["cli", "proj", "--output-dir", str(tmp_path)])

    assert result.exit_code != 0


# --- lib ---


def test_lib_creates_a_package_of_its_own_name(tmp_path: Path) -> None:
    with patch(
        "templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)
    ) as mock_run:
        result = runner.invoke(app, ["lib", "word-count", "-o", str(tmp_path)])

    assert result.exit_code == 0, result.output
    project = tmp_path / "word-count"
    assert (project / "word_count" / "services" / "__init__.py").exists()
    assert (project / "word_count" / "py.typed").exists()
    for rel in ["app", "package", "Dockerfile", "word_count/setup.py"]:
        assert not (project / rel).exists(), f"Copied: {rel}"
    pyproject = tomllib.loads((project / "pyproject.toml").read_text())
    assert pyproject["tool"]["templum"] == {"package": "word_count"}
    assert pyproject["tool"]["hatch"]["build"]["targets"]["wheel"] == {
        "packages": ["word_count"]
    }
    assert "scripts" not in pyproject["project"]
    claude_md = (project / "CLAUDE.md").read_text()
    assert "word_count/services/<name>/" in claude_md
    assert "app/services" not in claude_md
    add_call = next(c for c in mock_run.call_args_list if "add" in c.args[0])
    assert add_call.args[0] == ["uv", "add", f"templum~={version('templum')}"]


@pytest.mark.parametrize("name", ["1st", "class", "a.b"])
def test_lib_refuses_a_name_no_package_can_have(tmp_path: Path, name: str) -> None:
    result = runner.invoke(app, ["lib", name, "-o", str(tmp_path)])

    assert result.exit_code == 1
    assert not (tmp_path / name).exists()


# --- web ---


def test_web_creates_scaffold(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        result = runner.invoke(app, ["web", "my-api", "--output-dir", str(tmp_path)])

    assert result.exit_code == 0, result.output

    project = tmp_path / "my-api"
    expected = [
        "app/cli/main.py",
        "app/api.py",
        "app/config.py",
        "app/setup.py",
        "app/services/__init__.py",
        "tests/test_app.py",
        "scripts/check_feature_paths.py",
        ".github/workflows/checks.yml",
        "Dockerfile",
        "CLAUDE.md",
    ]
    for rel in expected:
        assert (project / rel).exists(), f"Missing: {rel}"
    # Dependency injection and authentication come from the runtime.
    for rel in ["app/main.py", "app/deps.py", "app/auth.py"]:
        assert not (project / rel).exists(), f"Copied: {rel}"


def test_web_renders_project_name(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        runner.invoke(app, ["web", "my-api", "--output-dir", str(tmp_path)])

    project = tmp_path / "my-api"
    claude_md = (project / "CLAUDE.md").read_text()
    assert '"my-api"' in (project / "app" / "config.py").read_text()
    assert 'CMD ["my-api", "serve", "uvicorn"]' in (project / "Dockerfile").read_text()
    assert "uv run my-api serve uvicorn --reload" in claude_md
    assert "{{" not in claude_md
    assert 'my-api = "app.cli.main:main"' in (project / "pyproject.toml").read_text()
    assert (
        'PROJECT_NAME = "my-api"' in (project / "app" / "cli" / "main.py").read_text()
    )


def test_web_adds_runtime_and_test_deps(tmp_path: Path) -> None:
    with patch(
        "templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)
    ) as mock_run:
        runner.invoke(app, ["web", "my-api", "--output-dir", str(tmp_path)])

    target = tmp_path / "my-api"
    assert (
        call(["uv", "add", *_WEB_DEPS], check=True, cwd=target)
        in mock_run.call_args_list
    )
    assert (
        call(["uv", "add", "--dev", *_WEB_DEV_DEPS], check=True, cwd=target)
        in mock_run.call_args_list
    )


def test_no_template_is_left_out_of_the_package() -> None:
    """hatchling leaves out what git ignores: a folder `lib` or `build`."""
    templates = Path(cli.__file__).parent / "templates"
    command = ["git", "check-ignore", "--stdin"]
    files = [str(path) for path in templates.rglob("*") if path.is_file()]
    kept = [
        file
        for file in files
        if not {"__pycache__", ".ruff_cache"} & {*Path(file).parts}
    ]

    ignored = subprocess.run(
        command, check=False, input="\n".join(kept), capture_output=True, text=True
    )

    assert ignored.stdout == ""
