"""Repository hygiene gate using only the Python standard library.

Checks:
1. All Python source files parse cleanly via ``ast.parse``.
2. Zero ``.pyc`` / ``.pyo`` bytecode files exist in the repository tree.
3. Zero ``.pdf`` files are committed or left in the repository tree.
4. Zero personal local machine paths appear in repository text files.
"""

from __future__ import annotations

import ast
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "build",
    "dist",
    ".pytest_cache",
    "node_modules",
}

BINARY_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".bmp",
    ".ico",
    ".tif",
    ".tiff",
    ".webp",
    ".whl",
    ".zip",
    ".tar",
    ".gz",
    ".7z",
    ".exe",
    ".dll",
    ".so",
    ".pyd",
    ".dylib",
}

# Build forbidden substrings programmatically so this script never contains literal
# personal-path tokens in its own source text.
_USER_TOKEN = "mark" + "penn"
FORBIDDEN_PATH_TOKENS: tuple[tuple[str, str], ...] = (
    ("username token", _USER_TOKEN),
    ("OneDrive local path (backslash)", "s:" + "\\" + "onedrive"),
    ("OneDrive local path (slash)", "s:" + "/" + "onedrive"),
    ("personal E-drive path (backslash)", "e:" + "\\" + _USER_TOKEN),
    ("personal E-drive path (slash)", "e:" + "/" + _USER_TOKEN),
    ("Windows user home path (backslash)", "c:" + "\\" + "users" + "\\"),
    ("Windows user home path (slash)", "c:" + "/" + "users" + "/"),
)


def _is_skipped(rel_parts: tuple[str, ...]) -> bool:
    for part in rel_parts[:-1]:
        if part in SKIP_DIRS or part.endswith(".egg-info"):
            return True
    return False


def check_repo_hygiene(root: Path = REPO_ROOT) -> list[str]:
    """Return a list of hygiene violation messages (empty list means pass)."""
    violations: list[str] = []
    py_checked = 0
    text_checked = 0

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if _is_skipped(rel.parts):
            continue

        suffix = path.suffix.lower()
        rel_posix = rel.as_posix()

        # 1. Zero compiled bytecode files
        if suffix in {".pyc", ".pyo"}:
            violations.append(f"[pyc] Bytecode file present: {rel_posix}")
            continue

        # 2. Zero PDF files in repo
        if suffix == ".pdf":
            violations.append(f"[pdf] PDF file present in repo: {rel_posix}")
            continue

        # Skip known binary assets from text/syntax scanning
        if suffix in BINARY_EXTENSIONS:
            continue

        # Skip __pycache__ non-pyc leftovers if any
        if "__pycache__" in rel.parts:
            continue

        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            content = path.read_text(encoding="utf-8", errors="ignore")

        # 3. Python syntax check
        if suffix == ".py":
            py_checked += 1
            try:
                ast.parse(content, filename=rel_posix)
            except SyntaxError as exc:
                violations.append(
                    f"[syntax] {rel_posix}:{exc.lineno}:{exc.offset}: {exc.msg}"
                )

        # 4. Personal / local path leak scan
        text_checked += 1
        lower_content = content.lower()
        for label, token in FORBIDDEN_PATH_TOKENS:
            if token in lower_content:
                for lineno, line in enumerate(content.splitlines(), start=1):
                    if token in line.lower():
                        violations.append(
                            f"[privacy] {rel_posix}:{lineno} matched {label}"
                        )
                        break

    if not violations:
        print(
            f"Repo hygiene OK: {py_checked} Python files parsed, "
            f"{text_checked} text files scanned, 0 .pyc, 0 .pdf, 0 privacy hits."
        )
    return violations


def main() -> int:
    violations = check_repo_hygiene(REPO_ROOT)
    if violations:
        print(f"Repo hygiene FAILED with {len(violations)} violation(s):", file=sys.stderr)
        for item in violations:
            print(f"  - {item}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
