"""Validate every published version with the local Git history (Python 3.11+)."""
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def blob(rev, path):
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Expected a path inside the repository, got {path}")
    return subprocess.check_output(
        ["git", "cat-file", "blob", f"{rev}:{path}"], cwd=ROOT, encoding="utf-8"
    )


def published(base):
    paths = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", base, "--", "catalog/"], cwd=ROOT, text=True
    )
    for name in paths.splitlines():
        path = PurePosixPath(name)
        if path.suffix != ".toml":
            continue
        previous = tomllib.loads(blob(base, path))
        current = tomllib.loads((ROOT / path).read_text(encoding="utf-8"))
        for version, source in previous.items():
            if version != "latest" and current.get(version) != source:
                raise ValueError(f"{name}: published version {version} was changed or removed")


def check(file, base):
    catalog = tomllib.loads(file.read_text(encoding="utf-8"))
    latest = catalog.pop("latest")
    if latest not in catalog:
        raise ValueError(f"{file.name}: no release for latest={latest!r}")
    for version, source in catalog.items():
        label = f"{file.stem}@{version}"
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            raise ValueError(f"{label}: expected an X.Y.Z version")
        rev = source["rev"]
        if not re.fullmatch(r"[0-9a-f]{40}", rev):
            raise ValueError(f"{label}: expected a full lowercase Git commit ID")
        if not source["git"].startswith("https://"):
            raise ValueError(f"{label}: expected an HTTPS Git URL")
        if source["git"] != "https://github.com/luma-lang/library.git":
            print(f"{label}: external repository, checked release metadata only")
            continue
        kind = subprocess.check_output(["git", "cat-file", "-t", rev], cwd=ROOT, text=True)
        if kind.strip() != "commit":
            raise ValueError(f"{label}: {rev} must name a commit")
        # PR-only commits can disappear on squash or rebase.
        subprocess.run(["git", "merge-base", "--is-ancestor", rev, base], cwd=ROOT, check=True)
        directory = PurePosixPath(source.get("subdir", ""))
        manifest = tomllib.loads(blob(rev, directory / "luma.toml"))
        package = manifest["package"]
        if (package["name"], package["version"]) != (file.stem, version):
            raise ValueError(f"{label}: {rev} declares {package['name']}@{package['version']}")
        entry = directory / manifest["lib"]["entry"]
        if not blob(rev, entry).strip():
            raise ValueError(f"{label}: empty library entry at {rev}:{entry}")
        print(f"{label}: checked {rev[:7]}:{entry}")


if __name__ == "__main__":
    base = os.environ.get("CATALOG_BASE") or "HEAD"
    published(base)
    for catalog in sorted((ROOT / "catalog").glob("*.toml")):
        check(catalog, base)
