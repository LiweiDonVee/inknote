"""Check the Git index for files covered by the repository's root .gitignore."""

import os
from pathlib import Path
import subprocess
import sys


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    if not (root / ".gitignore").is_file():
        print("Repository .gitignore is missing.", file=sys.stderr)
        return 1

    result = subprocess.run(
        ["git", "ls-files", "--cached", "--ignored", "--exclude-from=.gitignore", "-z"],
        cwd=root,
        stdout=subprocess.PIPE,
    )
    if result.returncode:
        return result.returncode
    if not result.stdout:
        print("Tracked paths comply with the repository .gitignore.")
        return 0

    print("Tracked paths match the repository .gitignore:", file=sys.stderr)
    for path in result.stdout.rstrip(b"\0").split(b"\0"):
        print(f"  {os.fsdecode(path)!r}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
