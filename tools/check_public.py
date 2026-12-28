#!/usr/bin/env python3
"""Refuse what must not be in a public repository, among the files Git tracks or has staged.

Looks for the registry of a person, a home folder, an e-mail address that is not an example, and
the private names of `.leak-patterns` (one regular expression per line; ignored by Git, so only the
person who has the list runs that part). A private name that is found is not printed. Secrets are
the work of gitleaks, which the hook and the pipeline run beside this.
"""
import re
import subprocess
import sys
from pathlib import Path

HOME = re.compile(r"/(?:Users|home)/(?!someone\b)[A-Za-z][\w.-]*")
EMAIL = re.compile(r"[\w.+-]+@(?!example\.(?:com|invalid)\b|users\.noreply\.github\.com\b)[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b")


def git(*arguments: str) -> str:
    return subprocess.run(["git", *arguments], capture_output=True, text=True, errors="replace", check=True).stdout


def problems(name: str, text: str, private: list[re.Pattern]) -> list[str]:
    found = []
    if Path(name).name.startswith("registry.toml"):
        found.append(f"{name}: a registry says which accounts a person has; only registry.example.toml belongs here")
    if any(pattern.search(name) for pattern in private):
        found.append("a file has a private name in its path")
    for number, line in enumerate(text.splitlines(), 1):
        for pattern, what in ((HOME, "a home folder"), (EMAIL, "an e-mail address")):
            if pattern.search(line):
                found.append(f"{name}:{number}: {what}")
        if any(pattern.search(line) for pattern in private):
            found.append(f"{name}:{number}: a private name")
    return found


def main() -> int:
    root = Path(git("rev-parse", "--show-toplevel").strip())
    patterns = root / ".leak-patterns"
    lines = patterns.read_text().splitlines() if patterns.exists() else []
    private = [re.compile(line, re.IGNORECASE) for line in lines if line.strip() and not line.startswith("#")]
    names = [name for name in git("-C", str(root), "ls-files", "-z").split("\0") if name]
    found = [problem for name in names for problem in problems(name, git("-C", str(root), "show", f":{name}"), private)]
    for problem in found:
        print(f"✗ {problem}", file=sys.stderr)
    if not found:
        print(f"✓ {len(names)} files, nothing private" + ("" if private else " (no .leak-patterns: private names not checked)"))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
