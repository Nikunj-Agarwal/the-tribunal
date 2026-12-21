"""Unit tests for the pre-commit secret scanner."""

from __future__ import annotations

from pathlib import Path

from src.scripts.pre_commit_check import (
    contains_openrouter_key,
    is_env_file,
    is_test_file,
    scan_staged_entries,
)


def _fake_token() -> str:
    return "sk-or-v1-" + "AbCdEf0123456789_xyz"


def test_secret_scanner_catches_fake_openrouter_key_in_non_test_file(tmp_path: Path) -> None:
    target = tmp_path / "src" / "leak.py"
    target.parent.mkdir(parents=True)
    target.write_text(f'API_KEY = "{_fake_token()}"\n', encoding="utf-8")

    violations = scan_staged_entries(
        ["src/leak.py"],
        lambda rel_path: (tmp_path / rel_path).read_bytes(),
    )

    assert len(violations) == 1
    assert "src/leak.py" in violations[0]
    assert contains_openrouter_key(target.read_text(encoding="utf-8")) is True


def test_secret_scanner_flags_env_files_and_allows_env_example(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("OPENROUTER_API_KEY=dummy\n", encoding="utf-8")
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / ".env").write_text("FOO=bar\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("FOO=bar\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("OPENROUTER_API_KEY=your-key-here\n", encoding="utf-8")

    assert is_env_file(".env") is True
    assert is_env_file("nested/.env") is True
    assert is_env_file(".env.local") is True
    assert is_env_file(".env.example") is False

    violations = scan_staged_entries(
        [".env", "nested/.env", ".env.local", ".env.example"],
        lambda rel_path: (tmp_path / rel_path).read_bytes(),
    )

    assert violations == [
        "Forbidden env file staged: .env",
        "Forbidden env file staged: nested/.env",
        "Forbidden env file staged: .env.local",
    ]


def test_secret_scanner_passes_clean_files_binaries_and_test_files(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "clean.py").write_text("VALUE = 42\n", encoding="utf-8")
    (tmp_path / "src" / "blob.bin").write_bytes(b"\x00\x01" + _fake_token().encode("utf-8"))
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_sample.py").write_text(
        f'FAKE = "{_fake_token()}"\n',
        encoding="utf-8",
    )

    assert is_test_file("tests/test_sample.py") is True
    assert is_test_file("src/test_sample.py") is False

    violations = scan_staged_entries(
        ["src/clean.py", "src/blob.bin", "tests/test_sample.py", "src/deleted.py"],
        lambda rel_path: (
            (tmp_path / rel_path).read_bytes() if (tmp_path / rel_path).is_file() else None
        ),
    )

    assert violations == []
