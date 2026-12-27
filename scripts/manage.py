"""Install complete Nexus modules without merging them into user-owned copies."""
import argparse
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
SKILL = STATE / "SKILL.md"
NOTICES = [Path("NOTICE.md"), Path("LICENSE"), Path("licenses/Lucide.txt")]
LAYOUT = Path("layouts/herdr-nexus.json")
PREVIEW = LAYOUT.with_suffix(".svg")
# Load the layout last. Uninstall in reverse order.
SLOTS = [*(Path("mods") / mod for mod in MODS), SKILL, STATE / "NOTICE.md", STATE / "LICENSE",
         STATE / "licenses", MARKER, PREVIEW, LAYOUT]
SECTION = "layout:herdr-nexus"
KEY = "cmd-shift-b"
BINDING = {"command": "layout.toggle", "args": {"id": "workers-panel"}}


def verify_home(home):
    for name in ("mods", "layouts", STATE):
        path = home / name
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError(f"需要普通目录，拒绝改写 {path}")


def shortcut(home, remove=False):
    """Return a compare-and-swap edit for the optional macOS binding."""
    path = home / "keys.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("使用快捷键选项需要 Herdr 已生成普通文件 keys.json")
    before = path.read_bytes()
    config = json.loads(before)
    if not isinstance(config, dict) or not isinstance(config.get(SECTION, {}), dict):
        raise ValueError("keys.json 结构异常")
    group = config.setdefault(SECTION, {})
    if remove:
        if group.get(KEY) != BINDING:
            return None  # the user changed or removed it
        del group[KEY]
        if not group:
            del config[SECTION]
    else:
        if any(KEY in config.get(section, {}) for section in (SECTION, "global", "terminal")):
            print(f"{KEY} 已有绑定，保留原设置。")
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
            raise ValueError("快捷键文件已变化，请重新检查。")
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
                raise FileExistsError(f"目标已存在，未覆盖 {dst}")
            (source / rel).rename(dst)
            moved.append(rel)
        apply_shortcut(edit)
    except BaseException:
        for rel in reversed(moved):
            (target / rel).rename(source / rel)
        raise


def stage_files(stage, binding):
    for folder in ("mods", "layouts", STATE):
        (stage / folder).mkdir()
    (stage / STATE / "licenses").mkdir()
    for rel in NOTICES:
        shutil.copyfile(ROOT / rel, stage / STATE / rel)
    for rel in (LAYOUT, PREVIEW):
        shutil.copyfile(ROOT / rel, stage / rel)
    shutil.copyfile(ROOT / "skills/herdr-nexus/SKILL.md", stage / SKILL)
    (stage / MARKER).write_text(json.dumps({"package": "herdr-nexus", "shortcut": binding}))
    for mod in MODS:
        src = ROOT / "mods" / mod
        dst = stage / "mods" / mod
        dst.mkdir()
        names = ["main.js", "mod.json", *(p.name for p in src.glob("*.svg"))]
        if mod == "nexus-orchestrate":
            names.append("batches.py")
        for name in names:
            path = src / name
            if path.is_symlink() or src.is_symlink():
                raise ValueError(f"模块包含外部链接 {path}")
            shutil.copyfile(path, dst / name)
    json.loads((stage / LAYOUT).read_text(encoding="utf-8"))


def check_mods(stage):
    for mod in MODS:
        subprocess.run(["herdr-app", "check", str(stage / "mods" / mod)], check=True, timeout=60)


def install(home, args):
    conflicts = [str(rel) for rel in SLOTS if os.path.lexists(home / rel)]
    if conflicts:
        raise ValueError("以下路径已存在，未写入任何文件\n" + "\n".join(conflicts))
    for exe in ("herdr-app", "hc"):
        if not shutil.which(exe):
            raise ValueError(f"请先安装 {exe} 并加入 PATH")
    if os.name != "posix":
        raise ValueError("当前支持 macOS 和 Linux 的本地终端")
    import fcntl, sqlite3  # required by the batch helper
    edit = shortcut(home) if args.shortcut else None
    if args.dry_run:
        print(f"预检通过。将安装 {len(MODS)} 个模块、布局、预览和编排说明到 {home}")
        return
    (home / STATE).mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home / STATE) as tmp:
        stage = Path(tmp)
        stage_files(stage, edit is not None)
        check_mods(stage)
        move_slots(stage, home, SLOTS, edit)
    print(f"安装成功。编排说明位于 {home / SKILL}")
    print("在 Herdr 中切换到 Herdr Nexus，或运行 herdr-app do layout.switch --name herdr-nexus")


def uninstall(home, args):
    marker = home / MARKER
    if marker.is_symlink() or not marker.is_file():
        raise ValueError("没有找到本安装器的记录，保留现有文件。")
    record = json.loads(marker.read_text())
    if record.get("package") != "herdr-nexus":
        raise ValueError("安装记录不匹配。")
    edit = shortcut(home, remove=True) if record.get("shortcut") and (home / "keys.json").exists() else None
    slots = [rel for rel in reversed(SLOTS) if os.path.lexists(home / rel)]
    if args.dry_run:
        print(f"将归档 {len(slots)} 项并保留数据库。")
        return
    if shutil.which("herdr-app"):
        status = subprocess.run(["herdr-app", "status"], capture_output=True, text=True, timeout=10)
        if status.returncode == 0 and json.loads(status.stdout).get("layout") == "herdr-nexus":
            raise ValueError("请先切换到其他布局或退出 Herdr，再卸载。")
    archive = Path(tempfile.mkdtemp(prefix="backup-", dir=home / STATE))
    move_slots(home, archive, slots, edit)
    print(f"已卸载并归档到 {archive}。Worker 配置和批次数据库已保留。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["install", "uninstall"])
    parser.add_argument("--dry-run", action="store_true", help="预检路径和依赖，不写文件")
    parser.add_argument("--shortcut", action="store_true", help="安装时尝试合并 macOS 的 Cmd+Shift+B")
    options = parser.parse_args()
    try:
        home = Path(os.environ.get("HERDR_APP_HOME") or Path.home() / ".config/herdr-app").expanduser().resolve()
        verify_home(home)
        (install if options.action == "install" else uninstall)(home, options)
    except (ValueError, OSError, subprocess.SubprocessError, ImportError) as error:
        sys.exit(str(error))
