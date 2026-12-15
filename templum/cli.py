import shutil
import subprocess
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import jinja2
import typer

_TEMPLATES_DIR = Path(__file__).parent / "templates"

_EMPTY_DEPS = [
    "typer>=0.15.0",
    "loguru>=0.7.3",
    "pydantic-settings>=2.13.1",
]

# The generated app runs on the templum runtime of the generator's minor
# version: a later minor version may break it. It is served by uvicorn; another
# server is another extra (gunicorn, hypercorn).
_WEB_DEPS = [
    f"templum[web,uvicorn]~={version('templum')}",
    "pydantic-settings>=2.13.1",
]
_WEB_DEV_DEPS = [
    "httpx2>=2.18.1",
    "pytest>=8.0.0",
    "pytest-asyncio>=0.24.0",
]

app = typer.Typer(help="Templum — project scaffold generator.", no_args_is_help=True)


# A callback makes typer dispatch by subcommand name instead of treating a
# lone command as the root.
@app.callback()
def _root() -> None:
    pass


NameArg = Annotated[str, typer.Argument(help="Project name.")]
OutputDirOpt = Annotated[
    Path,
    typer.Option("--output-dir", "-o", help="Parent directory for the new project."),
]
PythonOpt = Annotated[str, typer.Option("--python", "-p", help="Python version.")]


@app.command()
def empty(
    name: NameArg,
    output_dir: OutputDirOpt = Path("."),
    python: PythonOpt = "3.13",
) -> None:
    """Generate a CLI-only app named NAME."""
    target = _init_project(name, output_dir, python)

    typer.echo("Copying scaffold...")
    _copy_scaffold(_TEMPLATES_DIR / "empty", target)
    _render(target / "app" / "config.py", project_name=name)
    _render(target / "app" / "cli" / "main.py", project_name=name)
    _build_claude_md(target, "claude_empty.md.j2", project_name=name)
    _add_scripts_entry(target / "pyproject.toml", name, "app.cli.main:main")
    _add_deps(target, _EMPTY_DEPS)

    typer.echo(f"\nDone! Project '{name}' created at {target}")
    typer.echo(f"\n  cd {name}")
    typer.echo(f"  uv run {name} --help")


@app.command()
def web(
    name: NameArg,
    output_dir: OutputDirOpt = Path("."),
    python: PythonOpt = "3.13",
) -> None:
    """Generate a CLI app with the templum runtime and its api, named NAME."""
    target = _init_project(name, output_dir, python)

    typer.echo("Copying scaffold...")
    _copy_scaffold(_TEMPLATES_DIR / "web", target)
    _render(target / "app" / "config.py", project_name=name)
    _render(target / "Dockerfile", project_name=name)
    _render(target / "app" / "cli" / "main.py", project_name=name)
    _build_claude_md(target, "claude_web.md.j2", project_name=name)
    _add_scripts_entry(target / "pyproject.toml", name, "app.cli.main:main")
    _append_to_pyproject(
        target / "pyproject.toml",
        '[tool.pytest.ini_options]\nasyncio_default_fixture_loop_scope = "function"\n',
    )
    _add_deps(target, _WEB_DEPS)
    _add_deps(target, _WEB_DEV_DEPS, dev=True)

    typer.echo(f"\nDone! Project '{name}' created at {target}")
    typer.echo(f"\n  cd {name}")
    typer.echo(f"  uv run {name} serve uvicorn --reload")


def main() -> None:
    app()


def _init_project(name: str, output_dir: Path, python: str) -> Path:
    target = output_dir.resolve() / name

    if target.exists():
        typer.echo(f"Error: '{target}' already exists.", err=True)
        raise typer.Exit(1)

    typer.echo(f"Initializing '{name}'...")
    subprocess.run(
        # --no-workspace: a project generated inside another uv project stays
        # standalone instead of joining its workspace.
        [
            "uv",
            "init",
            "--bare",
            "--no-workspace",
            "--python",
            f">={python}",
            str(target),
        ],
        check=True,
    )
    return target


def _copy_scaffold(template_dir: Path, target: Path) -> None:
    for src in template_dir.iterdir():
        dst = target / src.name
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)


def _build_claude_md(target: Path, template_name: str, **variables: str) -> None:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(_TEMPLATES_DIR)),
        keep_trailing_newline=True,
        undefined=jinja2.StrictUndefined,
    )
    template = env.get_template(template_name)
    content = template.render(**variables)
    (target / "CLAUDE.md").write_text(content, encoding="utf-8")


def _render(path: Path, **variables: str) -> None:
    text = path.read_text(encoding="utf-8")
    for key, value in variables.items():
        text = text.replace(f"{{{{{key}}}}}", value)
    path.write_text(text, encoding="utf-8")


def _add_scripts_entry(pyproject_path: Path, project_name: str, entry: str) -> None:
    # `uv init --bare` makes no build system, and a project that is not built
    # is not installed, so its scripts would not exist.
    _append_to_pyproject(
        pyproject_path,
        f'[project.scripts]\n{project_name} = "{entry}"\n\n'
        "[build-system]\n"
        'requires = ["hatchling"]\n'
        'build-backend = "hatchling.build"\n\n'
        "[tool.hatch.build.targets.wheel]\n"
        'packages = ["app"]\n\n'
        # Its own ruff section, so ruff does not take the settings of a
        # repository the project is generated into.
        "[tool.ruff]\n",
    )


def _append_to_pyproject(pyproject_path: Path, section: str) -> None:
    text = pyproject_path.read_text(encoding="utf-8")
    pyproject_path.write_text(f"{text}\n{section}", encoding="utf-8")


def _add_deps(target: Path, deps: list[str], *, dev: bool = False) -> None:
    typer.echo("Adding dependencies...")
    subprocess.run(
        ["uv", "add", *(["--dev"] if dev else []), *deps], check=True, cwd=target
    )
