"""Pre-commit secret scan and static verification gate for The Tribunal."""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

OPENROUTER_KEY_PATTERN: re.Pattern[str] = re.compile(r"sk-or-v1-[A-Za-z0-9._-]{10,}")
NVIDIA_KEY_PATTERN: re.Pattern[str] = re.compile(r"nvapi-[A-Za-z0-9._-]{10,}")


def is_env_file(rel_path: str) -> bool:
    """Return True if the staged path is a dotenv secret file (excluding `.env.example`)."""
    name = Path(rel_path.replace("\\", "/")).name
    if name == ".env":
        return True
    return name.startswith(".env.") and name != ".env.example"


def is_test_file(rel_path: str) -> bool:
    """Return True if the staged path resides under the `tests/` directory."""
    parts = Path(rel_path.replace("\\", "/")).parts
    return bool(parts) and parts[0] == "tests"


def contains_openrouter_key(text: str) -> bool:
    """Return True if `text` contains an OpenRouter API key pattern."""
    return OPENROUTER_KEY_PATTERN.search(text) is not None


def contains_nvidia_key(text: str) -> bool:
    """Return True if `text` contains an NVIDIA API key pattern."""
    return NVIDIA_KEY_PATTERN.search(text) is not None


def scan_staged_entries(
    staged_paths: Sequence[str],
    read_bytes: Callable[[str], bytes | None],
) -> list[str]:
    """Check staged paths for forbidden `.env` files or provider API keys."""
    violations: list[str] = []
    for rel_path in staged_paths:
        if is_env_file(rel_path):
            violations.append(f"Forbidden env file staged: {rel_path}")
            continue
        if is_test_file(rel_path):
            continue
        raw = read_bytes(rel_path)
        if raw is None or b"\x00" in raw:
            continue
        text = raw.decode("utf-8", errors="ignore")
        if contains_openrouter_key(text):
            violations.append(f"Potential OpenRouter API key detected in staged file: {rel_path}")
        if contains_nvidia_key(text):
            violations.append(f"Potential NVIDIA API key detected in staged file: {rel_path}")
    return violations


def get_staged_files(repo_root: Path) -> list[str]:
    """Return staged Added/Copied/Modified/Renamed paths relative to `repo_root`."""
    proc = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"],
        cwd=repo_root,
        capture_output=True,
        check=True,
    )
    return [
        entry.decode("utf-8", errors="surrogateescape")
        for entry in proc.stdout.split(b"\x00")
        if entry
    ]


def read_staged_blob(repo_root: Path, rel_path: str) -> bytes | None:
    """Read the staged Git index blob for `rel_path`, or None if unavailable."""
    proc = subprocess.run(
        ["git", "show", f":{rel_path}"],
        cwd=repo_root,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def _run_subprocess_gate(label: str, cmd: Sequence[str], cwd: Path) -> bool:
    print(f"=== {label} ===", flush=True)
    proc = subprocess.run(list(cmd), cwd=cwd, check=False)
    if proc.returncode != 0:
        print(f"FAIL {label} (exit {proc.returncode})", file=sys.stderr, flush=True)
        return False
    print(f"PASS {label}", flush=True)
    return True


def run_pre_commit_checks(repo_root: Path | None = None) -> int:
    """Run staged secret scanning, ruff, mypy --strict, and asset validation."""
    root = repo_root if repo_root is not None else Path(__file__).resolve().parents[2]
    all_ok = True

    print("=== Staged Secret Scan ===", flush=True)
    try:
        staged = get_staged_files(root)
    except subprocess.CalledProcessError as exc:
        print(f"FAIL git diff --cached failed: {exc}", file=sys.stderr, flush=True)
        return 1

    violations = scan_staged_entries(staged, lambda path: read_staged_blob(root, path))
    if violations:
        for violation in violations:
            print(f"FAIL {violation}", file=sys.stderr, flush=True)
        all_ok = False
    else:
        print(f"PASS Staged secret scan ({len(staged)} staged file(s) checked)", flush=True)

    gates: list[tuple[str, list[str]]] = [
        ("ruff check src tests", [sys.executable, "-m", "ruff", "check", "src", "tests"]),
        ("mypy --strict src", [sys.executable, "-m", "mypy", "--strict", "src"]),
        (
            "validate_assets",
            [sys.executable, "-m", "src.scripts.validate_assets"],
        ),
    ]
    for label, cmd in gates:
        if not _run_subprocess_gate(label, cmd, root):
            all_ok = False

    return 0 if all_ok else 1


def main() -> int:
    """CLI entrypoint for pre-commit checks."""
    return run_pre_commit_checks()


if __name__ == "__main__":
    raise SystemExit(main())
