from pathlib import Path
from unittest.mock import MagicMock, call, patch

from typer.testing import CliRunner

from templum.cli import _EMPTY_DEPS, _WEB_DEPS, _WEB_DEV_DEPS, app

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


# --- empty ---


def test_empty_creates_scaffold(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        result = runner.invoke(app, ["empty", "my-tool", "--output-dir", str(tmp_path)])

    assert result.exit_code == 0, result.output

    project = tmp_path / "my-tool"
    expected = [
        "pyproject.toml",
        ".gitignore",
        "app/__init__.py",
        "app/config.py",
        "app/cli/__init__.py",
        "app/cli/main.py",
        "app/cli/hello.py",
        "CLAUDE.md",
    ]
    for rel in expected:
        assert (project / rel).exists(), f"Missing: {rel}"

    assert not (project / "Dockerfile").exists()


def test_empty_renders_project_name(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        runner.invoke(app, ["empty", "my-tool", "--output-dir", str(tmp_path)])

    config = (tmp_path / "my-tool" / "app" / "config.py").read_text()
    assert '"my-tool"' in config


def test_empty_renders_project_name_in_claude_md(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        runner.invoke(app, ["empty", "my-tool", "--output-dir", str(tmp_path)])

    claude_md = (tmp_path / "my-tool" / "CLAUDE.md").read_text()
    assert "uv run my-tool --help" in claude_md
    assert "{{ project_name }}" not in claude_md


def test_empty_passes_python_version_to_uv_init(tmp_path: Path) -> None:
    with patch(
        "templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)
    ) as mock_run:
        runner.invoke(
            app, ["empty", "my-tool", "--output-dir", str(tmp_path), "--python", "3.12"]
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


def test_empty_calls_uv_add_with_correct_deps(tmp_path: Path) -> None:
    with patch(
        "templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)
    ) as mock_run:
        runner.invoke(app, ["empty", "my-tool", "--output-dir", str(tmp_path)])

    add_call = next(c for c in mock_run.call_args_list if "add" in c.args[0])
    assert add_call == call(
        ["uv", "add", *_EMPTY_DEPS], check=True, cwd=tmp_path / "my-tool"
    )


def test_empty_adds_scripts_entry(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        runner.invoke(app, ["empty", "my-tool", "--output-dir", str(tmp_path)])

    pyproject = (tmp_path / "my-tool" / "pyproject.toml").read_text()
    assert "[project.scripts]" in pyproject
    assert 'my-tool = "app.cli.main:main"' in pyproject


def test_empty_fails_if_exists(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        runner.invoke(app, ["empty", "proj", "--output-dir", str(tmp_path)])
        result = runner.invoke(app, ["empty", "proj", "--output-dir", str(tmp_path)])

    assert result.exit_code != 0


# --- web ---


def test_web_creates_scaffold_with_feature_zone(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        result = runner.invoke(app, ["web", "my-api", "--output-dir", str(tmp_path)])

    assert result.exit_code == 0, result.output

    project = tmp_path / "my-api"
    expected = [
        "app/cli/main.py",
        "app/api.py",
        "app/config.py",
        "app/setups/local.py",
        "app/routers.py",
        "app/domains/__init__.py",
        "app/clients/__init__.py",
        "tests/test_app.py",
        "scripts/check_feature_paths.py",
        ".github/workflows/checks.yml",
        "Dockerfile",
        "CLAUDE.md",
    ]
    for rel in expected:
        assert (project / rel).exists(), f"Missing: {rel}"
    # Dependency injection and authentication come from the runtime.
    for rel in ["app/main.py", "app/deps.py", "app/auth.py", "app/setups/base.py"]:
        assert not (project / rel).exists(), f"Copied: {rel}"


def test_web_renders_project_name(tmp_path: Path) -> None:
    with patch("templum.cli.subprocess.run", side_effect=_make_side_effect(tmp_path)):
        runner.invoke(app, ["web", "my-api", "--output-dir", str(tmp_path)])

    project = tmp_path / "my-api"
    claude_md = (project / "CLAUDE.md").read_text()
    assert '"my-api"' in (project / "app" / "config.py").read_text()
    assert (
        'CMD ["my-api", "serve", "uvicorn", "--host", "0.0.0.0", "--port", "8000"]'
        in (project / "Dockerfile").read_text()
    )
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
