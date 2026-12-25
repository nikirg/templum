"""Adds parts to an existing project: files with stubs and hints to fill in."""

import keyword
import re
from pathlib import Path

import jinja2

from templum.project import Project
from templum.runtime.stored_name import name_from_title

_TEMPLATES_DIR = Path(__file__).parent / "templates" / "add"


def add_service(project: Project, path: str, has_router: bool) -> list[Path]:
    """``path`` is ``build``, or ``collection/build`` for a subservice. Raise
    ``ValueError`` for a wrong name or a missing main service,
    ``FileExistsError`` when there is such a service."""
    skipped = set() if has_router else {"router.py"}
    main, _, name = path.rpartition("/")
    if main:
        _check_name(main)
        if not (project.folder / "services" / main / "service.py").exists():
            raise ValueError(f"there is no service {main!r} to put {name!r} into")
    return _add(project, "service", "services", name, skipped, main)


def add_integration(project: Project, name: str) -> list[Path]:
    """Raises the same errors as ``add_service``."""
    return _add(project, "integration", "integrations", name, set())


def class_name(name: str) -> str:
    return "".join(word.capitalize() for word in name.split("_"))


def plural_name(name: str) -> str:
    return name_from_title(class_name(name))


def _check_name(name: str) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)*", name) or keyword.iskeyword(
        name
    ):
        raise ValueError(f"{name!r} is not a name in snake_case, such as payer_portal")


def _add(
    project: Project,
    kind: str,
    package: str,
    name: str,
    skipped: set[str],
    main: str = "",
) -> list[Path]:
    """``main`` is the service a subservice goes into."""
    _check_name(name)
    folder = project.folder / package / main / name
    if folder.exists():
        raise FileExistsError(f"{folder} already exists")

    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(_TEMPLATES_DIR / kind),
        keep_trailing_newline=True,
        undefined=jinja2.StrictUndefined,
    )
    plural = plural_name(name)
    folder.mkdir(parents=True)
    (folder.parent / "__init__.py").touch()
    (folder / "__init__.py").touch()
    created = []
    for template in sorted(env.list_templates()):
        file = folder / template.removesuffix(".j2")
        if file.name in skipped:
            continue
        text = env.get_template(template).render(
            root=project.package,
            has_setup=project.has_setup,
            has_api=project.has_api,
            name=name,
            package=f"{main}.{name}" if main else name,
            main=main,
            main_model=class_name(main or name),
            model=class_name(name),
            plural=plural,
            path=plural.replace("_", "-"),
        )
        file.write_text(text, encoding="utf-8")
        created.append(file)
    return created
