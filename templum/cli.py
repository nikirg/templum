import keyword
import shutil
import subprocess
from importlib.metadata import version
from pathlib import Path

import jinja2
import typer

from templum.check import find_problems, find_warnings
from templum.project import NotAProject, Project, read_project
from templum.scaffold import add_integration, add_service, class_name, plural_name

_TEMPLATES_DIR = Path(__file__).parent / "templates"

# The generated project runs on the templum of the generator's minor version: a
# later minor version may break it. Each kind takes only what it needs; storages
# are extras the project adds itself, such as templum[postgres].
_LIB_DEPS = [
    f"templum~={version('templum')}",
]
_CLI_DEPS = [
    f"templum~={version('templum')}",
    "pydantic-settings>=2.13.1",
    "typer>=0.15.0",
]
# Served by uvicorn; another server is another extra (gunicorn, hypercorn).
_WEB_DEPS = [
    f"templum[web,uvicorn]~={version('templum')}",
    "pydantic-settings>=2.13.1",
]
_DEV_DEPS = [
    "pytest>=8.0.0",
    "pytest-asyncio>=0.24.0",
]
_WEB_DEV_DEPS = [
    "httpx2>=2.18.1",
    "pytest>=8.0.0",
    "pytest-asyncio>=0.24.0",
]

_RUFF_LINT = """\
[tool.ruff.lint]
# TID251: the banned names below. S608: values formatted into SQL.
extend-select = ["TID251", "S608"]

[tool.ruff.lint.flake8-tidy-imports.banned-api]
"typing.Annotated".msg = "Write the default: `x: T = Depends(...)`, `x: int = Query(50)`."

[tool.ruff.lint.flake8-bugbear]
# Parameters of FastAPI and typer are declared as default values.
extend-immutable-calls = [
    "fastapi.Body",
    "fastapi.Cookie",
    "fastapi.Depends",
    "fastapi.File",
    "fastapi.Form",
    "fastapi.Header",
    "fastapi.Path",
    "fastapi.Query",
    "fastapi.Security",
    "templum.runtime.http.DependencyInjector.provide",
    "typer.Argument",
    "typer.Option",
]
"""

app = typer.Typer(
    help="Templum: creates projects, adds parts to them and checks them.",
    no_args_is_help=True,
)

add_app = typer.Typer(help="Add a part to a project.", no_args_is_help=True)
app.add_typer(add_app, name="add")


# A callback makes typer dispatch by subcommand name instead of treating a
# lone command as the root.
@app.callback()
def _root() -> None:
    pass


@app.command()
def lib(
    name: str = typer.Argument(..., help="Project name."),
    output_dir: Path = typer.Option(
        Path("."), "--output-dir", "-o", help="Parent directory for the new project."
    ),
    python: str = typer.Option("3.13", "--python", "-p", help="Python version."),
) -> None:
    """Generate a library named NAME: other projects import it, nothing runs it."""
    package = name.replace("-", "_").lower()
    if not package.isidentifier() or keyword.iskeyword(package):
        typer.echo(f"Error: no package can be called '{package}'", err=True)
        raise typer.Exit(1)
    target = _init_project(name, output_dir, python)

    typer.echo("Copying scaffold...")
    _copy_scaffold(_TEMPLATES_DIR / "library", target)
    (target / "package").rename(target / package)
    _render(target / "tests" / "test_package.py", package=package)
    _build_claude_md(target, "lib", project_name=name, package=package)
    _add_tools(target / "pyproject.toml", package)
    _append_to_pyproject(
        target / "pyproject.toml", f'[tool.templum]\npackage = "{package}"\n'
    )
    _add_deps(target, _LIB_DEPS)
    _add_deps(target, _DEV_DEPS, dev=True)

    typer.echo(f"\nDone! Project '{name}' created at {target}")
    typer.echo(f"\n  cd {name}")
    typer.echo("  uv run templum add service <name>")


@app.command()
def cli(
    name: str = typer.Argument(..., help="Project name."),
    output_dir: Path = typer.Option(
        Path("."), "--output-dir", "-o", help="Parent directory for the new project."
    ),
    python: str = typer.Option("3.13", "--python", "-p", help="Python version."),
) -> None:
    """Generate a command line tool named NAME."""
    target = _init_project(name, output_dir, python)

    typer.echo("Copying scaffold...")
    _copy_scaffold(_TEMPLATES_DIR / "cli", target)
    _render(target / "app" / "config.py", project_name=name)
    _render(target / "app" / "cli" / "main.py", project_name=name)
    _build_claude_md(target, "cli", project_name=name)
    _add_script(target / "pyproject.toml", name)
    _add_tools(target / "pyproject.toml", "app")
    _add_deps(target, _CLI_DEPS)
    _add_deps(target, _DEV_DEPS, dev=True)

    typer.echo(f"\nDone! Project '{name}' created at {target}")
    typer.echo(f"\n  cd {name}")
    typer.echo(f"  uv run {name} --help")


@app.command()
def web(
    name: str = typer.Argument(..., help="Project name."),
    output_dir: Path = typer.Option(
        Path("."), "--output-dir", "-o", help="Parent directory for the new project."
    ),
    python: str = typer.Option("3.13", "--python", "-p", help="Python version."),
) -> None:
    """Generate an api on the templum runtime, with its CLI, named NAME."""
    target = _init_project(name, output_dir, python)

    typer.echo("Copying scaffold...")
    _copy_scaffold(_TEMPLATES_DIR / "web", target)
    _render(target / "app" / "config.py", project_name=name)
    _render(target / "Dockerfile", project_name=name)
    _render(target / "app" / "cli" / "main.py", project_name=name)
    _build_claude_md(target, "web", project_name=name)
    _add_script(target / "pyproject.toml", name)
    _add_tools(target / "pyproject.toml", "app")
    _add_deps(target, _WEB_DEPS)
    _add_deps(target, _WEB_DEV_DEPS, dev=True)

    typer.echo(f"\nDone! Project '{name}' created at {target}")
    typer.echo(f"\n  cd {name}")
    typer.echo(f"  uv run {name} serve uvicorn --reload")


@app.command()
def check(
    folder: Path = typer.Argument(Path("."), help="Folder of the project."),
    fix: bool = typer.Option(
        True, "--fix/--no-fix", help="Fix what ruff and ty can fix themselves."
    ),
) -> None:
    """Check a project: ruff, ty and the rules of templum.

    What ruff and ty can fix they fix, so only the rest is left to do."""
    project = _read_project(folder)
    fixing = ["--fix"] if fix else []
    # Every check runs, so one run shows everything there is to do. Formatting
    # comes after the fixes.
    results = [
        _run_check(project, "ruff", "check", *fixing),
        _run_check(project, "ty", "check", *fixing),
        _run_check(project, "ruff", "format", *([] if fix else ["--check"])),
        _check_rules(project),
    ]
    if not all(results):
        raise typer.Exit(1)


def _run_check(project: Project, *command: str) -> bool:
    typer.echo(f"== {' '.join(command)}")
    return (
        subprocess.run(["uvx", *command], check=False, cwd=project.root).returncode == 0
    )


def _check_rules(project: Project) -> bool:
    typer.echo("== rules of templum")
    problems = find_problems(project)
    warnings = find_warnings(project)
    for problem in problems:
        typer.secho(f"error: {problem}", fg=typer.colors.RED)
    for warning in warnings:
        typer.secho(f"warning: {warning}", fg=typer.colors.YELLOW)
    if not problems and not warnings:
        typer.echo("All checks passed!")
    return not problems


@add_app.command("service")
def add_service_command(
    path: str = typer.Argument(
        ...,
        help="In snake_case, singular: payer. A part of a service: payer/contract.",
    ),
    router: bool | None = typer.Option(
        None,
        "--router/--no-router",
        help="Whether the service has HTTP routes; by default when there is an api.",
    ),
    folder: Path = typer.Option(Path("."), "--project", help="Folder of the project."),
) -> None:
    """Add services/PATH with stubs to fill in."""
    project = _read_project(folder)
    has_router = project.has_api if router is None else router
    try:
        files = add_service(project, path, has_router)
    except (ValueError, FileExistsError) as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from None
    _finish_created(files)
    main, _, name = path.rpartition("/")
    root = project.package
    package = path.replace("/", ".")
    service = f"{class_name(name)}Service"
    typer.echo(
        f"\nIn {root}/setup.py:"
        if project.has_setup
        else "\nThe app that uses the library creates it:"
    )
    typer.echo(f"  from {root}.services.{package}.service import {service}")
    typer.echo(f"  {name}_service = {service}()")
    if main:
        main_service = f"{class_name(main)}Service"
        argument = f"{plural_name(name)}={name}_service"
        typer.echo(f"  {main}_service = {main_service}(..., {argument})")
        typer.echo(f"\n{main_service} keeps it: self.{plural_name(name)}")
    else:
        typer.echo(f"  self.register({name}_service)")
    if has_router:
        typer.echo(f"\nIn {root}/api.py:")
        typer.echo(f"  from {root}.services.{package}.router import {name}_router")
        typer.echo(f"  api.include_router({name}_router)")


@add_app.command("integration")
def add_integration_command(
    name: str = typer.Argument(..., help="In snake_case: payer_portal."),
    folder: Path = typer.Option(Path("."), "--project", help="Folder of the project."),
) -> None:
    """Add integrations/NAME, the way to an outside system, with stubs to fill in."""
    project = _read_project(folder)
    try:
        files = add_integration(project, name)
    except (ValueError, FileExistsError) as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from None
    _finish_created(files)
    root = project.package
    model = class_name(name)
    if not project.has_setup:
        typer.echo("\nThe app that uses the library creates it:")
        typer.echo(f"  from {root}.integrations.{name}.client import {model}Client")
        return
    typer.echo(f"\nIn {root}/config.py:")
    typer.echo(f"  from {root}.integrations.{name}.config import {model}Config")
    typer.echo(f"  {name.upper()}: {model}Config = Field(default=...)")
    typer.echo(f"\nIn {root}/setup.py, then pass it to the services that need it:")
    typer.echo(f"  from {root}.integrations.{name}.client import {model}Client")
    typer.echo(f"  {name}_client = {model}Client(config.{name.upper()})")
    typer.echo(f"  self.register({name}_client)")


def main() -> None:
    app()


def _read_project(folder: Path) -> Project:
    try:
        return read_project(folder)
    except NotAProject as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(2) from None


def _finish_created(files: list[Path]) -> None:
    # Where lines break depends on how long the name is.
    subprocess.run(["uvx", "ruff", "format", "--quiet", *files], check=False)
    typer.echo("Created:")
    for file in files:
        typer.echo(f"  {file}")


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


def _build_claude_md(
    target: Path, kind: str, project_name: str, package: str = "app"
) -> None:
    """``kind`` is ``web``, ``cli`` or ``lib``."""
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(_TEMPLATES_DIR)),
        keep_trailing_newline=True,
        undefined=jinja2.StrictUndefined,
    )
    template = env.get_template("claude.md.j2")
    content = template.render(kind=kind, project_name=project_name, package=package)
    (target / "CLAUDE.md").write_text(content, encoding="utf-8")


def _render(path: Path, **variables: str) -> None:
    text = path.read_text(encoding="utf-8")
    for key, value in variables.items():
        text = text.replace(f"{{{{{key}}}}}", value)
    path.write_text(text, encoding="utf-8")


def _add_script(pyproject_path: Path, name: str) -> None:
    _append_to_pyproject(
        pyproject_path, f'[project.scripts]\n{name} = "app.cli.main:main"\n'
    )


def _add_tools(pyproject_path: Path, package: str) -> None:
    # `uv init --bare` makes no build system, and a project that is not built
    # is not installed: its scripts would not exist, a library not be found.
    _append_to_pyproject(
        pyproject_path,
        "[build-system]\n"
        'requires = ["hatchling"]\n'
        'build-backend = "hatchling.build"\n\n'
        "[tool.hatch.build.targets.wheel]\n"
        f'packages = ["{package}"]\n\n'
        # Its own ruff section, so ruff does not take the settings of a
        # repository the project is generated into.
        "[tool.ruff]\n\n" + _RUFF_LINT,
    )
    _append_to_pyproject(
        pyproject_path,
        '[tool.pytest.ini_options]\nasyncio_default_fixture_loop_scope = "function"\n',
    )


def _append_to_pyproject(pyproject_path: Path, section: str) -> None:
    text = pyproject_path.read_text(encoding="utf-8")
    pyproject_path.write_text(f"{text}\n{section}", encoding="utf-8")


def _add_deps(target: Path, deps: list[str], *, dev: bool = False) -> None:
    typer.echo("Adding dependencies...")
    subprocess.run(
        ["uv", "add", *(["--dev"] if dev else []), *deps], check=True, cwd=target
    )
