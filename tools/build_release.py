from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

INCLUDE_DIRS = ["app", "tests", "tools", "docs", "samples"]
INCLUDE_FILES = [
    "README.md",
    "CHANGELOG.md",
    "VERSION",
    "requirements.txt",
    "pytest.ini",
    "run.py",
    ".env.example",
]
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


def version() -> str:
    return (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def build() -> Path:
    release_dir = ROOT / "release"
    release_dir.mkdir(exist_ok=True)
    target = release_dir / f"gst-invoice-inbox-{version()}.zip"
    if target.exists():
        target.unlink()
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in INCLUDE_FILES:
            path = ROOT / name
            if path.exists():
                archive.write(path, name)
        for folder in INCLUDE_DIRS:
            base = ROOT / folder
            if not base.exists():
                continue
            for path in sorted(base.rglob("*")):
                if path.is_dir() or SKIP_PARTS.intersection(path.parts):
                    continue
                if path.suffix in {".pyc", ".pyo"}:
                    continue
                archive.write(path, path.relative_to(ROOT).as_posix())
    return target


if __name__ == "__main__":
    archive = build()
    size_mb = archive.stat().st_size / (1024 * 1024)
    with zipfile.ZipFile(archive) as handle:
        count = len(handle.namelist())
    print(f"Wrote {archive} ({count} files, {size_mb:.2f} MB)")
