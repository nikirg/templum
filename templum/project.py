"""What templum needs to know of a project it works on."""

import tomllib
from dataclasses import dataclass
from pathlib import Path


class NotAProject(Exception):
    """There is no package of a project in the folder."""


@dataclass(frozen=True)
class Project:
    root: Path
    package: str
    """The package with the code: ``app``, or the name of a library."""

    @property
    def folder(self) -> Path:
        return self.root / self.package

    @property
    def has_setup(self) -> bool:
        """A library has none: the app that uses it creates its services."""
        return (self.folder / "setup.py").exists()

    @property
    def has_api(self) -> bool:
        return (self.folder / "api.py").exists()


def read_project(root: Path) -> Project:
    """The package is ``app`` unless pyproject.toml names another one::

    [tool.templum]
    package = "word_count"
    """
    root = root.resolve()
    package = "app"
    file = root / "pyproject.toml"
    if file.exists():
        try:
            settings = tomllib.loads(file.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as error:
            raise NotAProject(f"{file} is not valid: {error}") from error
        package = settings.get("tool", {}).get("templum", {}).get("package", package)
    if not isinstance(package, str) or not package.isidentifier():
        raise NotAProject(f"{package!r} of [tool.templum] is not a name of a package")
    project = Project(root=root, package=package)
    if not project.folder.is_dir():
        raise NotAProject(f"no package `{package}` in {root}")
    return project
