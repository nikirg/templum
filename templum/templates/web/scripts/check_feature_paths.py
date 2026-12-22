"""Fail when a change touches files outside the feature zone.

A feature is one of a closed set of changes (an entity with its
schemas, router and access policy, a handler, a query, a client, their tests, and
their wiring in the setup and the router list), and each lives in known
paths. A change outside them is not wrong by itself, but it is not a feature:
it changes the framework of the product and needs an engineer's review.

Usage: python scripts/check_feature_paths.py <base ref>   (default: origin/main)
"""

import subprocess
import sys

FEATURE_ZONE = (
    "app/domains/",
    "app/queries/",
    "app/clients/",
    "app/setups/local.py",
    "app/routers.py",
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
