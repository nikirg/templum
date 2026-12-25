"""Fail when a change touches files outside the feature zone.

A feature is a service in a folder of its own, its tests and migrations, and
its wiring in the setup and the api. A change outside them is not wrong by
itself, but it is not a feature: an engineer has to review it.

Usage: python scripts/check_feature_paths.py <base ref>   (default: origin/main)
"""

import subprocess
import sys

FEATURE_ZONE = (
    "app/services/",
    "app/integrations/",
    "app/setup.py",
    "app/api.py",
    "app/config.py",
    "migrations/",
    "tests/",
)


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "origin/main"
    changed = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    outside = [path for path in changed if not path.startswith(FEATURE_ZONE)]
    if not outside:
        print("Every change is inside the feature zone.")
        return 0
    print("Changes outside the feature zone (need an engineer's review):")
    for path in outside:
        print(f"  {path}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
