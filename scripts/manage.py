"""Install complete Nexus modules without merging them into user-owned copies."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODS = ("nexus-pane", "nexus-spaces", "nexus-tabs", "nexus-worker-agents",
        "nexus-workspace-chrome", "nexus-workspace-status", "nexus-orchestrate", "nexus-dispatch")
STATE = Path("herdr-nexus")
MARKER = STATE / "installation.json"
LEDGER = STATE / "batches.sqlite3"
SKILL = STATE / "SKILL.md"
NOTICES = [Path("NOTICE.md"), Path("LICENSE"), Path("licenses/Lucide.txt")]
LAYOUT = Path("layouts/herdr-nexus.json")
PREVIEW = LAYOUT.with_suffix(".svg")
# Load the layout last. Uninstall in reverse order.
SLOTS = [*(Path("mods") / mod for mod in MODS), SKILL, STATE / "NOTICE.md", STATE / "LICENSE",
         STATE / "licenses", MARKER, PREVIEW, LAYOUT]
EDITOR_FILES = ("jsconfig.json", "gpui-kit.d.ts")
SECTION = "layout:herdr-nexus"
KEY = "cmd-shift-b"
BINDING = {"command": "layout.toggle", "args": {"id": "workers-panel"}}


def verify_home(home):
    if not home.is_absolute():
        raise ValueError("HERDR_APP_HOME must be an absolute path.")
    for name in ("mods", "layouts", STATE):
        path = home / name
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError(f"Expected a directory without symlinks at {path}")
    if (home / LEDGER).is_symlink() or ((home / LEDGER).exists() and not (home / LEDGER).is_file()):
        raise ValueError(f"Expected a regular database file at {home / LEDGER}")


def shortcut(home, remove=False):
    """Return a compare-and-swap edit for the optional macOS binding."""
    path = home / "keys.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("Open Herdr first. The shortcut option requires a regular keys.json file.")
    before = path.read_bytes()
    config = json.loads(before)
    if not isinstance(config, dict) or not isinstance(config.get(SECTION, {}), dict):
        raise ValueError("Unexpected keys.json structure.")
    group = config.setdefault(SECTION, {})
    if remove:
        if group.get(KEY) != BINDING:
            return None  # the user changed or removed it
        del group[KEY]
        if not group:
            del config[SECTION]
    else:
        if any(KEY in config.get(section, {}) for section in (SECTION, "global", "terminal")):
            print(f"Keeping the existing binding for {KEY}.")
            return None
        group[KEY] = BINDING
    after = (json.dumps(config, indent=2, ensure_ascii=False) + "\n").encode()
    return path, before, after


def apply_shortcut(edit):
    if edit is None:
        return
    path, before, after = edit
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".nexus-key-", delete=False) as out:
        pending = Path(out.name)
        out.write(after)
    try:
        if path.is_symlink() or path.read_bytes() != before:
            raise ValueError("Key bindings changed during setup. Check keys.json and try again.")
        pending.chmod(stat.S_IMODE(path.stat().st_mode))
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def move_slots(source, target, slots, edit):
    moved = []
    try:
        for rel in slots:
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if os.path.lexists(dst):
                raise FileExistsError(f"Refusing to overwrite {dst}")
            (source / rel).rename(dst)
            moved.append(rel)
        apply_shortcut(edit)
    except BaseException:
        for rel in reversed(moved):
            (target / rel).rename(source / rel)
        raise


def payload():
    """Map reviewed source paths to their destinations under the app home."""
    for rel in NOTICES:
        yield rel, STATE / rel
    for rel in (LAYOUT, PREVIEW):
        yield rel, rel
    yield Path("skills/herdr-nexus/SKILL.md"), SKILL
    for mod in MODS:
        folder = Path("mods") / mod
        for name in ("main.js", "mod.json", *(p.name for p in sorted((ROOT / folder).glob("*.svg")))):
            yield folder / name, folder / name
    helper = Path("mods/nexus-orchestrate/batches.py")
    yield helper, helper


def source_files():
    files = list(payload())
    for src, _ in files:
        path = ROOT / src
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f"Expected a regular source file at {path}")
        if path.suffix == ".json":
            json.loads(path.read_bytes())
    return files


def fingerprints(home):
    result = {}
    for slot in SLOTS:
        if slot == MARKER:
            continue
        root = home / slot
        if root.is_symlink():
            raise ValueError(f"Refusing to follow symlink {root}")
        for path in (root, *root.rglob("*")):
            if path.is_symlink() or not (path.is_file() or path.is_dir()):
                raise ValueError(f"Missing file, unexpected file type or symlink at {path}")
            # Herdr creates these on first load. Keep the user's copies on upgrade.
            if path.parent == root and slot.parent == Path("mods") and path.is_file() and path.name in EDITOR_FILES:
                continue
            result[str(path.relative_to(home))] = (
                "dir" if path.is_dir() else hashlib.sha256(path.read_bytes()).hexdigest())
    return result


def installation(home, *, verify=False):
    marker = home / MARKER
    if marker.is_symlink() or not marker.is_file():
        raise ValueError("No Herdr Nexus installation record found. Existing files were left in place.")
    record = json.loads(marker.read_bytes())
    if not isinstance(record, dict) or record.get("package") != "herdr-nexus" or type(record.get("shortcut")) is not bool:
        raise ValueError("Invalid Herdr Nexus installation record.")
    if verify:
        expected = record.get("files")
        if not isinstance(expected, dict) or not expected:
            raise ValueError("Installation record has no file hashes. Back up and review local changes "
                             "before uninstalling and reinstalling.")
        actual = fingerprints(home)
        changed = sorted(k for k in expected.keys() | actual.keys() if actual.get(k) != expected.get(k))
        if changed:
            raise ValueError("Local changes detected. Review these paths before retrying.\n" + "\n".join(changed))
    return record


def check_mods(stage):
    for mod in MODS:
        subprocess.run(["herdr-app", "check", str(stage / "mods" / mod)], check=True, timeout=60)


def uses_nexus(layout):
    if not layout.is_file() or layout.is_symlink():
        return False
    content = layout.read_text(encoding="utf-8")
    return any(f'"{mod}"' in content for mod in MODS)


def require_inactive(home):
    if not shutil.which("herdr-app"):
        if (home / "herdr-app.sock").exists():
            raise ValueError("Could not check the running Herdr window.")
        return
    status = subprocess.run(["herdr-app", "status"], capture_output=True, text=True, timeout=10)
    if status.returncode:
        if (home / "herdr-app.sock").exists():
            raise ValueError("Could not check the running Herdr window.")
        return
    window = json.loads(status.stdout)
    name = window["layout"]
    layout = home / "layouts" / (name + ".json")
    if name == LAYOUT.stem or uses_nexus(layout) or any(item in MODS for item in window.get("overlays", [])):
        raise ValueError("Close Nexus dialogs and switch to a layout without Nexus modules, or quit Herdr.")


def stage_files(stage, binding, files, source, restored):
    if restored is not None:
        for slot in SLOTS:
            src, dst = source / slot, stage / slot
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, symlinks=True)
            else:
                shutil.copyfile(src, dst, follow_symlinks=False)
        if installation(stage, verify=True) != restored:
            raise ValueError("Archive changed. Run the preflight again.")
    else:
        for src, rel in files:
            (stage / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / src, stage / rel, follow_symlinks=False)
    digests = fingerprints(stage)
    check_mods(stage)
    if fingerprints(stage) != digests:
        raise ValueError("Files changed during module checks.")
    (stage / MARKER).write_text(json.dumps({"package": "herdr-nexus", "shortcut": binding,
                                            "files": digests}, indent=2, sort_keys=True) + "\n")


def replace_installation(home, stage, old):
    require_inactive(home)
    if installation(home, verify=True) != old:
        raise ValueError("Installation record changed. Run the preflight again.")
    for mod in MODS:
        for name in EDITOR_FILES:
            rel = Path("mods") / mod / name
            if (home / rel).is_file():
                shutil.copy2(home / rel, stage / rel)
    archive = Path(tempfile.mkdtemp(prefix="upgrade-", dir=home / STATE))
    move_slots(home, archive, reversed(SLOTS), None)
    try:
        if installation(archive, verify=True) != old:
            raise ValueError("Installation record changed during archiving.")
        move_slots(stage, home, SLOTS, None)
    except BaseException:
        move_slots(archive, home, SLOTS, None)
        raise
    print(f"Saved previous installation in {archive}\nTo restore it, run ./install.sh --rollback {archive.name}")


def install(home, args):
    import sqlite3  # Check the batch helper's dependency before installing files.

    upgrade, rollback = args.upgrade, args.rollback
    replacing = upgrade or rollback is not None
    old = None
    if replacing:
        old = installation(home, verify=True)
    else:
        conflicts = [str(rel) for rel in SLOTS if os.path.lexists(home / rel)]
        if conflicts:
            raise ValueError("These paths already exist. No files were overwritten.\n" + "\n".join(conflicts))
    for exe in ("herdr-app", "hc"):
        if not shutil.which(exe):
            raise ValueError(f"Install {exe} and add it to PATH.")
    if os.name != "posix":
        raise ValueError("Herdr Nexus requires a local POSIX environment.")
    edit = shortcut(home) if args.shortcut else None
    files = source = restored = None
    if rollback is not None:
        if not rollback.startswith("upgrade-") or Path(rollback).name != rollback:
            raise ValueError("Use the upgrade-* directory name printed during the upgrade.")
        source = home / STATE / rollback
        if source.is_symlink():
            raise ValueError("The archive must not be a symlink.")
        verify_home(source)
        restored = installation(source, verify=True)
    else:
        files = source_files()
    if args.dry_run:
        action = "restore" if rollback is not None else "upgrade" if upgrade else "install"
        print(f"Preflight passed. Would {action} {len(MODS)} modules, layout, preview and skill in {home}")
        if replacing:
            print("Finish active work, close Nexus dialogs and switch away from Nexus before applying changes.")
        return

    (home / STATE).mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home / STATE) as tmp:
        stage = Path(tmp)
        binding = old["shortcut"] if old else edit is not None
        stage_files(stage, binding, files, source, restored)
        verify_home(home)
        if replacing:
            replace_installation(home, stage, old)
        else:
            move_slots(stage, home, SLOTS, edit)
    print(f"Herdr Nexus installed. Skill available at {home / SKILL}")
    print("To activate the layout, run herdr-app do layout.switch --name herdr-nexus")


def uninstall(home, args):
    record = installation(home)
    dependents = [path.name for path in (home / "layouts").glob("*.json")
                  if path != home / LAYOUT and uses_nexus(path)]
    if dependents:
        raise ValueError("These layouts still use Nexus modules. Update or archive them before uninstalling.\n"
                         + "\n".join(sorted(dependents)))
    edit = shortcut(home, remove=True) if record.get("shortcut") and (home / "keys.json").exists() else None
    slots = [rel for rel in reversed(SLOTS) if os.path.lexists(home / rel)]
    if args.dry_run:
        print(f"Would archive {len(slots)} items and keep the database.")
        return
    require_inactive(home)
    archive = Path(tempfile.mkdtemp(prefix="backup-", dir=home / STATE))
    move_slots(home, archive, slots, edit)
    print(f"Herdr Nexus uninstalled. Files archived in {archive}\nWorker profiles and batch history were kept.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Manage the local Herdr Nexus installation.")
    commands = parser.add_subparsers(dest="action", required=True)
    setup = commands.add_parser("install", prog="./install.sh", allow_abbrev=False,
                                description="Install Herdr Nexus in the Herdr configuration directory.")
    setup.add_argument("--dry-run", action="store_true", help="check paths, dependencies and conflicts without writing files")
    mode = setup.add_mutually_exclusive_group()
    mode.add_argument("--shortcut", action="store_true", help="add Cmd+Shift+B on first install if available (macOS)")
    mode.add_argument("--upgrade", action="store_true", help="verify and replace program files, keeping data and preferences")
    mode.add_argument("--rollback", metavar="upgrade-NAME", help="restore archived program files, keeping current data")
    remove = commands.add_parser("uninstall", prog="./uninstall.sh", allow_abbrev=False,
                                 description="Archive Herdr Nexus program files and keep profiles and batch history.")
    remove.add_argument("--dry-run", action="store_true", help="check dependencies and preview removal without writing files")
    options = parser.parse_args()
    try:
        import fcntl
        home = Path(os.environ.get("HERDR_APP_HOME") or Path.home() / ".config/herdr-app").expanduser()
        verify_home(home)
        # Serialize installers without a persistent lock file or database writes.
        if not options.dry_run:
            if options.action == "install" and not (options.upgrade or options.rollback):
                home.mkdir(mode=0o700, parents=True, exist_ok=True)
            lock = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            verify_home(home)
        (install if options.action == "install" else uninstall)(home, options)
    except (ValueError, OSError, subprocess.SubprocessError, ImportError) as error:
        sys.exit(str(error))
