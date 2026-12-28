"""Build a source archive from the installable files and a small documentation allowlist."""
from pathlib import Path
import tarfile

if __package__:
    from . import manage
else:
    import manage


def sources():
    for src, _ in manage.source_files():
        yield src
    for name in ("README.md", "README.zh-CN.md", "RECIPE.md", "CHANGELOG.md", "preview.png", "docs/workers.png", "install.sh",
                 "uninstall.sh", "scripts/manage.py", "scripts/package.py",
                 "tests/test_batches.py", "tests/test_install.py", "tests/test_panel.js"):
        yield Path(name)


def build():
    output = manage.ROOT / "dist/herdr-nexus.tar.gz"
    output.parent.mkdir(exist_ok=True)
    temporary = output.with_suffix(".tmp")
    try:
        with tarfile.open(temporary, "w:gz", dereference=True) as archive:
            for rel in sources():
                path = manage.ROOT / rel
                if not path.is_file() or path.resolve() != path:
                    raise ValueError(f"Expected a regular source file at {rel}")
                info = archive.gettarinfo(str(path), "herdr-nexus/" + rel.as_posix())
                info.uid = info.gid = info.mtime = 0
                info.uname = info.gname = ""
                info.mode = 0o755 if rel.suffix == ".sh" else 0o644
                with path.open("rb") as data:
                    archive.addfile(info, data)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    print(output)


if __name__ == "__main__":
    build()
