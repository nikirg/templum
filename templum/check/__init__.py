"""The rules of templum projects, checked without running the code.

``templum check`` runs them after ruff and ty. A rule is a function that reads
``Code`` and yields a line per problem.
"""

from pathlib import Path

from templum.check.architecture import find_broken_rules, find_doubtful_places
from templum.check.code import Code, read_package
from templum.check.stored_names import find_shared_names
from templum.check.stubs import find_stubs
from templum.project import Project

__all__ = ["find_problems", "find_warnings"]


def find_problems(project: Project) -> list[str]:
    """One line per problem, with the file and line it is in."""
    app = read_package(project.folder, project.package)
    templum = read_package(Path(__file__).parents[1], "templum")
    everything = Code(
        package=app.package, modules=app.modules | templum.modules, unreadable=[]
    )
    return sorted(
        [
            *app.unreadable,
            *find_broken_rules(app, everything),
            *find_shared_names(app, everything),
        ]
    )


def find_warnings(project: Project) -> list[str]:
    """Places to look at again. They may be right, so they fail nothing."""
    app = read_package(project.folder, project.package)
    return sorted([*find_doubtful_places(app), *find_stubs(app)])
