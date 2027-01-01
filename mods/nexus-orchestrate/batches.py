"""Local Herdr desktop dispatch, placement and batch review."""
import argparse
import base64
import binascii
from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import sys
import time
import uuid

APP_HOME = Path(os.environ.get("HERDR_APP_HOME") or Path.home() / ".config/herdr-app").expanduser()
DB = APP_HOME / "herdr-nexus" / "batches.sqlite3"
MASTER_TAB = "master"
WORKER_TAB = re.compile(r"workers-(\d{2,})")
DISPATCH_INTERVAL = 2.0


def command(*args, timeout=20):
    out = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if out.returncode:
        raise ValueError((out.stderr or out.stdout).strip() or f"{args[0]} exited {out.returncode}")
    return json.loads(out.stdout or "{}")


def operate(action, **params):
    return command("herdr-app", "do", action, json.dumps(params))


def locations(spaces):
    for space in spaces:
        for tab in space["tabs"]:
            for pane in tab["terminals"]:
                if pane.get("terminal"):
                    yield pane["terminal"], space, tab


def topology():
    return command("herdr-app", "ls")["spaces"]


def locate(spaces, address):
    matches = [(space, tab) for terminal, space, tab in locations(spaces) if terminal == address]
    if len(matches) > 1:
        raise ValueError(f"无法唯一定位终端 {address} 的窗格。")
    return next(iter(matches), None)


def main_location(spaces, main):
    found = locate(spaces, main)
    if found is None:
        raise ValueError(f"找不到主终端 {main} 的窗格。请核对当前会话，再显式传入 --main 终端地址。")
    return found


def tab_terminals(tab):
    return [pane.get("terminal") for pane in tab["terminals"]]


@contextmanager
def layout_lock():
    with (DB.parent / "layout.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@contextmanager
def dispatch_slot():
    """Space out core requests across CLI processes sharing this ledger."""
    with DB.with_suffix(".dispatch.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        lock.seek(0)
        last = lock.read()
        if last:
            elapsed = time.monotonic() - float(last)
            # Ignore a timestamp from before a reboot.
            if 0 <= elapsed < DISPATCH_INTERVAL:
                time.sleep(DISPATCH_INTERVAL - elapsed)
        yield
        lock.truncate(0)
        lock.write(str(time.monotonic()))


def is_live_worker(main, address):
    if not address:
        return False
    terminal = command("hc", "get", address, "--json")
    return terminal["state"] == "live" and terminal["parent"] == main and bool(terminal["labels"].get("worker"))


def register(db, main):
    with layout_lock():
        space, tab = main_location(topology(), main)
        space_id = space["id"]
        if command("hc", "get", main, "--json")["state"] != "live":
            raise ValueError("主终端已退出。请确认当前主终端并传入 --main。")
        siblings = [address for address in tab_terminals(tab) if address != main]
        if any(not is_live_worker(main, address) for address in siblings):
            raise ValueError("主会话页签还有其他窗格。请先让当前主会话使用独占页签，再登记 master。")

        old = db.execute("select main from space_mains where space=?", (space_id,)).fetchone()
        previous = [other for other in space["tabs"] if other["id"] != tab["id"] and other["name"] == MASTER_TAB]
        if previous and (len(previous) != 1 or not old or tab_terminals(previous[0]) != [old["main"]]):
            raise ValueError("所在 Space 的 master 名称已被其他页签使用。请核对主会话归属。")
        for address in siblings:
            place_worker(main, address, migrating=True)
        _, current = main_location(topology(), main)
        if current["id"] != tab["id"] or tab_terminals(current) != [main]:
            raise ValueError("主会话窗格布局已变化，请核对后重新登记。")
        if previous:
            operate("tab.rename", id=previous[0]["id"], name="")
        if current["name"] != MASTER_TAB:
            operate("tab.rename", id=current["id"], name=MASTER_TAB)
        command("hc", "label", main, "role=main", "--json")
        db.execute("delete from space_mains where main=? and space<>?", (main, space_id))
        db.execute("""insert into space_mains(space,main) values(?,?)
                      on conflict(space) do update set main=excluded.main""", (space_id, main))
        db.commit()
    print(space_id)


def migrate_history(db):
    # Only unassigned records can move. A later Space rename or terminal move
    # must never rewrite the ownership of an already filed batch.
    owners = {}
    for terminal, space, _ in locations(topology()):
        owners.setdefault(terminal, set()).add(space["id"])
    changed = 0
    for main, spaces in owners.items():
        if len(spaces) == 1:
            changed += db.execute("update batches set space=? where space is null and main=?",
                                  (next(iter(spaces)), main)).rowcount
    print(json.dumps({"assigned": changed, "unassigned": db.execute(
        "select count(*) from batches where space is null").fetchone()[0]}))


def worker_tab_number(tab):
    match = WORKER_TAB.fullmatch(tab["name"])
    if match:
        number = int(match[1])
        if number and tab["name"] == f"workers-{number:02d}":
            return number
    return None


def focus_terminal(tab, address):
    pane = next(p for p in tab["terminals"] if p.get("terminal") == address)
    operate("pane.focus", pane=pane["pane"])


def wait_for_placement(address, *, placed):
    for _ in range(40):
        found = locate(topology(), address)
        if bool(found) == placed:
            return found
        time.sleep(.1)
    raise ValueError(f"终端 {address} 的{'放置' if placed else '移出'}尚未确认。")


def keep_terminal(address, direction):
    # The window learns of a new core address asynchronously.
    for attempt in range(20):
        try:
            operate("terminal.keep", terminal=address, place=direction)
            return wait_for_placement(address, placed=True)
        except ValueError as exc:
            if "no running terminal" not in str(exc) or attempt == 19:
                raise
            time.sleep(.15)


def spanning_worker(sizes, dimension):
    largest = max(sizes, key=lambda address: sizes[address][dimension])
    others = [size[dimension] for address, size in sizes.items() if address != largest]
    extent = sizes[largest][dimension]
    # Allow for pane padding and the divider, but reject a parked PTY's
    # default size or a mixture of measurements from different layouts.
    cross = "rows" if dimension == "cols" else "cols"
    parallel = [s[cross] for s in sizes.values()]
    if (extent > max(others) + 1 and sum(others) - 2 <= extent <= sum(others) + max(6, sum(others) * .1)
            and max(parallel) - min(parallel) <= 2):
        return largest
    return None


def worker_split(sizes, full):
    # A focus change is not evidence of pane geometry during a redraw.
    first = next(iter(sizes))
    if len(sizes) == 2:
        horizontal = all(s["cols"] < full["cols"] * .8 and
                         abs(s["rows"] - full["rows"]) <= 2 for s in sizes.values())
        vertical = all(s["rows"] < full["rows"] * .8 and
                       abs(s["cols"] - full["cols"]) <= 2 for s in sizes.values())
        if horizontal:
            return first, "down"
        if vertical:
            return first, "right"
    elif len(sizes) == 3:
        # The other two panes on this very tab are a better reference than
        # the hidden lead after a sidebar toggle.
        wide = spanning_worker(sizes, "cols")
        tall = spanning_worker(sizes, "rows")
        if wide and not tall:
            return wide, "right"
        if tall and not wide:
            return tall, "down"


def stable_sizes(addresses, valid, error):
    previous = None
    for _ in range(20):
        sizes = {}
        for address in addresses:
            terminal = command("hc", "get", address, "--json")
            sizes[address] = {k: terminal[k] for k in ("cols", "rows")}
        if sizes == previous and valid(sizes):
            return sizes
        previous = sizes
        time.sleep(.1)
    raise ValueError(error)


def master_size(master, main):
    def measure():
        return stable_sizes([main], lambda sizes: min(sizes[main].values()) > 0,
                            "无法确认主窗格尺寸，请检查布局后重试 place。")[main]

    focus_terminal(master, main)
    size = measure()
    if len(master["terminals"]) == 1:
        return size
    # During register the old master may still be split with its children.
    # Measure both zoom positions and leave the original one in place.
    pane = next(p["pane"] for p in master["terminals"] if p.get("terminal") == main)
    operate("pane.zoom", pane=pane)
    try:
        other = measure()
        return {k: max(size[k], other[k]) for k in size}
    finally:
        operate("pane.zoom", pane=pane)


def grid_ready(sizes, full):
    if len(sizes) in (2, 3):
        return worker_split(sizes, full) is not None
    if len(sizes) not in (1, 4):
        return False
    for dimension in ("cols", "rows"):
        values = [s[dimension] for s in sizes.values()]
        scale = 2 if len(sizes) == 4 else 1
        if max(values) - min(values) > 2:
            return False
        if any(abs(v * scale - full[dimension]) > max(6, full[dimension] * .12) for v in values):
            return False
    return True


def settle_worker_tab(tab, full):
    # Keeping the terminal only confirms membership. Select the tab until
    # the core reports the resulting PTY sizes, including on a place retry.
    operate("tab.select", id=tab["id"])
    addresses = tab_terminals(tab)
    sizes = stable_sizes(addresses, lambda sizes: grid_ready(sizes, full),
                         f"无法确认 {tab['name']} 的分格尺寸。请检查布局后重试 place。")
    if len(addresses) == 1:
        return addresses[0], "right"
    return worker_split(sizes, full)


def place_worker(main, address, *, migrating=False):
    spaces = topology()
    space, master = main_location(spaces, main)
    if not migrating and (master["name"] != MASTER_TAB or tab_terminals(master) != [main]):
        raise ValueError("当前主会话需要独占 master 页签。请核对布局后重新 register。")
    if not is_live_worker(main, address):
        raise ValueError(f"{address} 不是该主会话的在运行 worker。")
    existing = locate(spaces, address)
    if existing and existing[0]["id"] != space["id"]:
        raise ValueError(f"worker {address} 已在另一个 Space 中，请核对归属。")

    tabs = sorted((tab for tab in space["tabs"] if worker_tab_number(tab) and tab["id"] != master["id"]),
                  key=worker_tab_number)
    try:
        full = master_size(master, main)
        if existing:
            tab = existing[1]
            if worker_tab_number(tab) and len(tab["terminals"]) <= 4 and all(
                    is_live_worker(main, child) for child in tab_terminals(tab)):
                settle_worker_tab(tab, full)
                return
        target = next((tab for tab in tabs if 1 <= len(tab["terminals"]) < 4 and all(
            is_live_worker(main, child) for child in tab_terminals(tab))), None)
        number = worker_tab_number(tabs[-1]) + 1 if tabs else 1
        name = f"workers-{number:02d}"
        if not target and existing and existing[1]["id"] != master["id"] and tab_terminals(existing[1]) == [address]:
            # A confirmed worker tab may already exist after a manual keep or a rename failure.
            operate("tab.rename", id=existing[1]["id"], name=name)
            settle_worker_tab(existing[1], full)
            return
        if existing:
            operate("terminal.park", terminal=address)
            wait_for_placement(address, placed=False)
        if target:
            anchor, direction = settle_worker_tab(target, full)
            focus_terminal(target, anchor)
        else:
            if tabs:
                # A new tab is inserted next to the selected one.
                operate("tab.select", id=tabs[-1]["id"])
            else:
                focus_terminal(master, main)
            direction = "tab"
        placed_space, placed_tab = keep_terminal(address, direction)
        if placed_space["id"] != space["id"] or (target and placed_tab["id"] != target["id"]):
            raise ValueError(f"worker {address} 的放置位置发生变化，请核对其实际页签。")
        if not target:
            if tab_terminals(placed_tab) != [address] or placed_tab["id"] in {tab["id"] for tab in space["tabs"]}:
                raise ValueError(f"worker {address} 的新页签尚未确认。")
            operate("tab.rename", id=placed_tab["id"], name=name)
        settle_worker_tab(placed_tab, full)
    finally:
        focus_terminal(master, main)


def place(main, address):
    # Keep operations use the focused pane. Serialize layout changes across dispatches.
    with layout_lock():
        place_worker(main, address)


def launch_args(text):
    argv = shlex.split(text)
    if not argv or not argv[0].strip():
        raise ValueError("请填写启动命令。")
    return argv


def worker_path():
    # Keep the core's search order; supplement it with this local caller's tools.
    path_result = command("hc", "exec", "--json", "--", "/usr/bin/printenv", "PATH")
    if (not isinstance(path_result, dict) or path_result.get("code") not in (0, 1)
            or path_result.get("truncated") is not False or path_result.get("timed_out")):
        raise ValueError("无法读取本机 core 的程序搜索路径。")
    core_path = os.defpath
    if path_result["code"] == 0:
        payload = path_result.get("stdout")
        if not isinstance(payload, str):
            raise ValueError("hc exec 的 stdout 缺失或类型异常。")
        try:
            raw = base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("hc exec 的 PATH 输出不是有效的 Base64。") from exc
        if b"\x00" in raw:
            raise ValueError("core 的 PATH 含有空字节。")
        # Remove only the newline added by printenv, after decoding hc's stdout.
        core_path = os.fsdecode(raw[:-1] if raw.endswith(b"\n") else raw) or os.defpath
    paths = core_path.split(os.pathsep) + [p for p in os.get_exec_path() if os.path.isabs(p)]
    return os.pathsep.join(dict.fromkeys(paths))


def start_worker(main, worker, batch, cwd, name, argv, path):
    # terminal.run preserves the configured argv, including hc's template lookup.
    params = {"argv": argv, "parent": main, "caller": main, "cwd": cwd, "name": name,
              "keep": True, "die_with_parent": True, "wait": False,
              "labels": {"worker": worker, "batch": batch},
              "env": {"PATH": path}}
    request = {"jsonrpc": "2.0", "id": 1, "method": "terminal.run", "params": params}
    # A template may wait for readiness and an unfinished draft in the core.
    with subprocess.Popen(["hc", "connect"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        proc.stdin.write(json.dumps(request) + "\n")
        proc.stdin.flush()
        try:
            for line in proc.stdout:
                response = json.loads(line)
                if response.get("id") == 1:
                    if "error" in response:
                        raise ValueError(json.dumps(response["error"], ensure_ascii=False))
                    return response["result"]
        finally:
            proc.stdin.close()
    raise ValueError("启动回执中断，请先按父终端及批次标签核对实际终端。")


def task_envelope(row):
    role = json.loads(row["snapshot"])["name"] if row["snapshot"] else row["worker"]
    batch = row["batch"]
    return (f"[TASK_DISPATCH] batch={batch} worker={role}. Read {row['task']} by itself first. "
            "Follow its read/write scope before any workspace inspection or other checks. "
            "End your reply with exactly one unquoted line, substituting actual values: "
            f"[WORKER_COMPLETE] batch={batch} report=<absolute report path>, "
            f"[WORKER_QUESTION] batch={batch} <question>, or "
            f"[WORKER_BLOCKED] batch={batch} <reason>.")


def check_owner(terminal, row, batch):
    labels = terminal["labels"]
    if (terminal["parent"] != row["main"] or labels.get("worker") != row["worker"]
            or labels.get("batch") != batch or not terminal.get("cwd")
            or Path(terminal["cwd"]).resolve() != Path(row["cwd"]).resolve()):
        raise ValueError("终端的父项、角色、批次标签或启动目录与记录不符。")


def program_name(value):
    name = Path(value).name.casefold()
    if re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", name):
        return "python"
    return name


def check_launch(terminal, row, batch):
    check_owner(terminal, row, batch)
    if row["launch_pid"] and row["launch_pid"] != terminal.get("pid"):
        raise ValueError("原 worker 已退出或被替换，请按原配置新开终端。")
    profile = json.loads(row["snapshot"]) if row["snapshot"] else {}
    actual = terminal.get("argv") or []
    configured = json.loads(row["start_argv"]) if row["start_argv"] else []
    if not configured and profile:
        configured = launch_args(profile["launch"])
    if not actual:
        raise ValueError("无法核对 worker 启动命令。")
    if terminal.get("template"):
        expected = configured[0] if configured else row["program"]
        if (terminal["template"] != expected or len(actual) != 3
                or program_name(actual[0]) != "sh" or actual[1] != "-c"):
            raise ValueError("worker 模板与原启动记录不符。")
        command_line = launch_args(actual[2])
    else:
        command_line = actual[:-1] if actual[-1].startswith("[TASK_DISPATCH] ") else actual
        if (configured and command_line != configured) or (
                not configured and program_name(actual[0]) != program_name(row["program"] or "")):
            raise ValueError("worker 启动命令与原记录不符。")
    return profile, command_line


def check_recipient(terminal, row, batch):
    if terminal["state"] != "live":
        raise ValueError("原 worker 已退出或被替换，请按原配置新开终端。")
    profile, command_line = check_launch(terminal, row, batch)
    fg = terminal.get("foreground") or {}
    if fg.get("cwd"):
        directory = Path(fg["cwd"]).resolve()
        project = Path(row["cwd"]).resolve()
        if directory != project and project not in directory.parents:
            raise ValueError("worker 前台工作目录已离开本批项目。")
    exe = program_name(command_line[0])
    front = fg.get("argv") or []
    names = {program_name(s) for s in (fg.get("name"), *front[:1]) if s}
    shells = {"sh", "bash", "zsh", "fish", "dash", "ksh", "tcsh", "csh"}
    interpreters = {"python", "node", "ruby", "perl"}
    if exe in interpreters:
        # An interpreter alone does not identify the running script.
        arguments = front[1:]
        if arguments and arguments[-1].startswith("[TASK_DISPATCH] "):
            arguments = arguments[:-1]
        matches = exe in names and bool(front) and arguments == command_line[1:]
    else:
        agents = {exe, program_name(profile.get("agent", ""))} - shells - interpreters - {""}
        if "kimi" in agents:
            agents.add("kimi-code")  # Kimi 2 reports this process title under Node.
        matches = bool(names & agents)
        if not matches and len(front) > 1 and names & interpreters:
            matches = program_name(front[1]) in agents
    if not matches:
        raise ValueError("前台程序与原 worker 不符或无法确认，请核对终端后新开批次。")


def migrate_batch_states(db):
    """Also repair legacy states written after an upgrade or rollback."""
    legacy = {
        "派发中": "dispatching", "已派发": "dispatched", "待验收": "awaiting_review",
        "已通过": "approved", "待答复": "needs_input", "需返修": "needs_revision",
        "受阻": "blocked", "派发异常": "dispatch_failed", "已接续": "superseded",
    }
    version = db.execute("pragma user_version").fetchone()[0]
    placeholders = ",".join("?" for _ in legacy)
    if version and not db.execute(f"select 1 from batches where state in ({placeholders}) limit 1",
                                  tuple(legacy)).fetchone():
        return
    db.execute("begin immediate")
    db.executemany("update batches set state=? where state=?",
                   [(new, old) for old, new in legacy.items()])
    if db.execute("pragma user_version").fetchone()[0] == 0:
        db.execute("pragma user_version = 1")
    db.commit()


def timeline(rows):
    """Rows are newest first. Only a delivered batch supersedes earlier work."""
    seen = set()
    for row in rows:
        terminal = (row["space"], row["main"], row["address"])
        historical = row["state"] == "superseded" or terminal in seen
        yield {**row, "historical": historical}
        if row["address"] and row["state"] not in {"dispatching", "dispatch_failed"}:
            seen.add(terminal)


def send_envelope(address, row):
    # hc owns draft_wait, including changes to it while a person's draft is active.
    command("hc", "send", address, task_envelope(row), "--json", timeout=None)


def manage_profiles(db, a):
    if a.action == "profiles":
        rows = db.execute("select * from profiles order by rowid")
        print(json.dumps([dict(row) for row in rows], ensure_ascii=False))
        return
    if a.action == "remove-profile":
        changed = db.execute("delete from profiles where id=? and version=?", (a.id, a.version))
    else:
        values = tuple(text.strip() for text in (a.name, a.duty, a.agent, a.launch))
        if not all(values):
            raise ValueError("请填写名称、职责、Agent 和启动命令。")
        launch_args(values[-1])
        if not a.id:
            profile_id = "role-" + uuid.uuid4().hex[:12]
            db.execute("insert into profiles(id,name,duty,agent,launch) values(?,?,?,?,?)",
                       (profile_id, *values))
            print(profile_id)
            return
        changed = db.execute("""update profiles set name=?, duty=?, agent=?, launch=?, version=version+1
                                where id=? and version=?""", (*values, a.id, a.version))
    if changed.rowcount != 1:
        raise ValueError("配置已变更，请重新打开后再编辑。")
    print(a.id)


def read_profile(db, worker):
    row = db.execute("select * from profiles where id=?", (worker,)).fetchone()
    return dict(row) if row else None


def check_profile(db, worker, expected):
    current = read_profile(db, worker)
    if expected is None:
        if current:
            raise ValueError("已有角色必须使用 --profile 派发。")
        return
    if not current:
        raise ValueError("Worker 配置已删除，请重新核对角色并新开会话。")
    if current != {k: v for k, v in expected.items() if k != "launch_version"}:
        raise ValueError("Worker 配置版本或职责已变更，请重新核对角色并新开会话。")


def resume_profile(previous, profile, keep_launch):
    if not previous["snapshot"]:
        if profile:
            raise ValueError("此终端没有该角色的启动快照，请按配置新开会话。")
        return None
    if not profile:
        raise ValueError("此终端使用角色配置启动，不能以 --worker 续派。")
    original = json.loads(previous["snapshot"])
    if any(original.get(k) != profile[k] for k in ("id", "name", "duty")):
        raise ValueError("角色名称或职责已变更，请核对任务范围后按新配置新开会话。")
    changed = (original["agent"] != profile["agent"] or
               launch_args(original["launch"]) != launch_args(profile["launch"]))
    if changed and not keep_launch:
        raise ValueError("启动配置已变更。用新配置新开会话，或以 --keep-launch 明确沿用原终端的启动配置。")
    # Keep the reviewed role version separate from the process's launch version.
    return {**profile, "agent": original["agent"], "launch": original["launch"],
            "launch_version": original.get("launch_version", original["version"])}


def claim_handoff(db, row, profile, *, retry=False):
    # Never sleep or wait on hc with a SQLite write transaction open. Commit
    # the final check/claim immediately before handing control to the core.
    with dispatch_slot(), db:
        if row["address"]:
            terminal = command("hc", "get", row["address"], "--json")
            check_recipient(terminal, row, row["batch"])
            status = (terminal.get("status") or {}).get("state")
            if status not in (None, "idle", "done"):
                raise ValueError(f"{row['address']} 尚未就绪：{status}")
        db.execute("begin immediate")
        check_profile(db, row["worker"], profile)
        owner = db.execute("select main from space_mains where space=?", (row["space"],)).fetchone()
        if not owner or owner["main"] != row["main"]:
            raise ValueError("原主会话登记已变更，请核对批次归属。")
        if row["address"]:
            latest = db.execute("""select rowid from batches where main=? and address=?
                                   order by rowid desc limit 1""", (row["main"], row["address"])).fetchone()
            if not latest or latest["rowid"] != row["rowid"]:
                raise ValueError("Stale or unknown batch")
        changed = db.execute("""update batches set state='dispatching', unsent=0
                                where rowid=? and main=? and worker=? and batch=? and address is ?
                                and state=? and unsent=1""",
                             (row["rowid"], row["main"], row["worker"], row["batch"], row["address"],
                              "dispatch_failed" if retry else "dispatching"))
        if changed.rowcount != 1:
            raise ValueError("批次状态已变化，请核对台账，避免重复派发。")


def dispatch(db, a):
    task = Path(a.task)
    if not task.is_absolute() or not Path(a.cwd).is_absolute():
        raise ValueError("Expected absolute task and project paths")
    brief = task.read_text(encoding="utf-8")
    if not brief.strip() or not Path(a.cwd).is_dir():
        raise ValueError("需要非空任务单和存在的项目目录。")
    profile = None
    if a.profile:
        profile = read_profile(db, a.profile)
        if not profile:
            raise ValueError("找不到指定的 Worker 配置。")
        if a.profile_version is not None and profile["version"] != a.profile_version:
            raise ValueError("Worker 配置版本已变更，请重新核对任务单。")
        if a.argv:
            raise ValueError("配置派发使用保存的启动命令。")
        a.worker = profile["id"]
    elif a.profile_version is not None:
        raise ValueError("--profile-version 需要 --profile。")
    else:
        check_profile(db, a.worker, None)
    if a.keep_launch and not (profile and a.resume):
        raise ValueError("--keep-launch 仅用于续派已有配置的终端。")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,29}", a.worker):
        raise ValueError("Invalid worker name")
    if not re.fullmatch(r"[0-9]{1,3}[a-z]?(?:-[a-z0-9_-]+)?", a.batch):
        raise ValueError("Invalid batch number")
    key = (a.main, a.worker, a.batch)
    argv = a.argv[1:] if a.argv[:1] == ["--"] else a.argv
    if profile:
        argv = launch_args(profile["launch"])
    parent_space, master = main_location(topology(), a.main)
    terminal = command("hc", "get", a.resume, "--json") if a.resume else None
    space = parent_space["id"]
    db.execute("begin immediate")
    check_profile(db, a.worker, profile)
    owner = db.execute("select main from space_mains where space=?", (space,)).fetchone()
    if not owner or owner["main"] != a.main:
        raise ValueError("当前终端尚未登记为所在 Space 的主会话。")
    if master["name"] != MASTER_TAB or tab_terminals(master) != [a.main]:
        raise ValueError("当前主会话需要独占 master 页签。请核对布局后重新 register。")
    previous = None
    effective = profile
    if a.resume:
        previous = db.execute("""select rowid, * from batches where main=? and address=?
                                 order by rowid desc limit 1""", (a.main, a.resume)).fetchone()
        if not previous or previous["worker"] != a.worker or Path(previous["cwd"]).resolve() != Path(a.cwd).resolve():
            raise ValueError("此终端不属于该角色或项目。")
        effective = resume_profile(previous, profile, a.keep_launch)
        if previous["state"] not in {"needs_input", "blocked", "approved", "needs_revision", "dispatch_failed"}:
            raise ValueError("上一批尚未交付或验收，请先核对台账。")
        check_recipient(terminal, previous, previous["batch"])
    program = effective["agent"] if effective else (Path(argv[0]).name if argv else None)
    snapshot = json.dumps(effective, ensure_ascii=False) if effective else None
    start_argv = previous["start_argv"] if previous else json.dumps(argv)
    pid = terminal.get("pid") if previous else None
    title = next((s.lstrip("# ").strip() for s in brief.splitlines() if s.startswith("# ")), task.stem)
    cursor = db.execute("""insert into batches(main,worker,batch,task,cwd,title,state,created_at,program,snapshot,
                           space,address,start_argv,launch_pid,unsent) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
                        (*key, str(task), a.cwd, title, "dispatching", int(time.time()), program or (previous["program"] if previous else None),
                         snapshot, space, a.resume, start_argv, pid))
    rowid = cursor.lastrowid
    db.commit()
    row = db.execute("select rowid,* from batches where rowid=?", (rowid,)).fetchone()
    address = a.resume
    unsent = True
    placed = False
    try:
        parent = command("hc", "get", a.main, "--json")
        if parent["state"] != "live" or parent["labels"].get("role") != "main":
            raise ValueError("Registered main terminal is unavailable")
        if a.resume:
            check_recipient(command("hc", "get", address, "--json"), previous, previous["batch"])
            command("hc", "label", address, f"batch={a.batch}", "--json")
            claim_handoff(db, row, profile)
            unsent = False
            send_envelope(address, row)
        else:
            if not argv:
                raise ValueError("Missing agent command")
            interactive = a.delivery == "send" or (a.delivery is None and Path(argv[0]).name == "kimi")
            slug = a.worker[:23].replace(".", "-")
            name = f"w-{slug}-{uuid.uuid4().hex[:6]}"
            path = worker_path()
            claim_handoff(db, row, profile)
            unsent = False
            result = start_worker(a.main, a.worker, a.batch, a.cwd, name,
                                  argv if interactive else [*argv, task_envelope(row)], path)
            address = result["address"]
            receipt = result.get("first_message") or {}
            unsent = interactive or receipt.get("sent") is False
            db.execute("update batches set address=?, unsent=? where rowid=? and state='dispatching'",
                       (address, int(unsent), rowid))
            db.commit()
            terminal = command("hc", "get", address, "--json")
            db.execute("update batches set launch_pid=? where rowid=?", (terminal.get("pid"), rowid))
            db.commit()
            if receipt.get("sent") is False:
                raise ValueError(f"{address} 首条消息未送达：{receipt.get('reason') or 'core 未提供原因'}")
            if interactive:
                # Show readiness/trust dialogs while the worker is waiting for input.
                place(a.main, address)
                placed = True
                ready = command("hc", "wait", address, "--timeout", "60", "--json", timeout=65)
                if ready.get("reason") != "status" or ready.get("status") not in {"idle", "done"}:
                    raise ValueError(f"{address} 首条任务尚未发送，请检查就绪界面：{ready}")
                row = db.execute("select rowid,* from batches where rowid=?", (rowid,)).fetchone()
                claim_handoff(db, row, profile)
                unsent = False  # From here a transport failure has an unknown delivery outcome.
                send_envelope(address, row)
        set_dispatched(db, rowid)
    except (Exception, KeyboardInterrupt) as exc:
        if isinstance(exc, KeyboardInterrupt) and not unsent:
            raise  # The core may already have accepted this task.
        db.execute("""update batches set address=coalesce(address,?), state='dispatch_failed', note=?, unsent=?
                      where rowid=? and state='dispatching'""", (address, str(exc), int(unsent), rowid))
        db.commit()
        raise
    if not placed:
        try:
            place(a.main, address)
        except Exception as exc:
            status = command("hc", "get", address, "--json")
            if status.get("state") == "finished" and status.get("exit_code") not in (None, 0):
                reason = f"{address} 启动后退出（{status['exit_code']}），请用 hc read {address} 查看程序输出。"
                db.execute("update batches set state='dispatch_failed', note=? where rowid=? and state='dispatched'", (reason, rowid))
                db.commit()
                raise ValueError(reason) from exc
            db.execute("update batches set note=? where rowid=? and state='dispatched'",
                       (f"已派发，窗格放置待核实：{exc}", rowid))
            db.commit()
    print(address)


def set_dispatched(db, rowid):
    # A verified reply may have arrived while the sender was still returning.
    db.execute("update batches set state='dispatched', unsent=0, note=null where rowid=? and state='dispatching'", (rowid,))
    db.commit()


def deliver(db, row):
    if row["state"] != "dispatch_failed" or not row["unsent"]:
        raise ValueError("仅可补投明确未送达的任务；请先核对当前回合和报告。")
    main, address = row["main"], row["address"]
    space, tab = main_location(topology(), main)
    owner = db.execute("select main from space_mains where space=?", (space["id"],)).fetchone()
    if (not owner or owner["main"] != main or space["id"] != row["space"] or
            tab["name"] != MASTER_TAB or tab_terminals(tab) != [main]):
        raise ValueError("请在仍登记为当前主会话的原终端补投。")
    if not Path(row["task"]).read_text(encoding="utf-8").strip():
        raise ValueError("原任务单为空。")
    profile = json.loads(row["snapshot"]) if row["snapshot"] else None
    claim_handoff(db, row, profile, retry=True)
    try:
        send_envelope(address, row)
    except Exception as exc:
        db.execute("update batches set state='dispatch_failed', note=? where rowid=? and state='dispatching'",
                   (str(exc), row["rowid"]))
        db.commit()
        raise
    set_dispatched(db, row["rowid"])
    print(address)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--main", default=os.environ.get("HC_TERMINAL_ID"))
    sub = p.add_subparsers(dest="action", required=True)
    listing = sub.add_parser("list")
    scope = listing.add_mutually_exclusive_group()
    scope.add_argument("--space")
    scope.add_argument("--unassigned", action="store_true")
    sub.add_parser("register")
    sub.add_parser("migrate-history")
    sub.add_parser("recorded-spaces")
    purge = sub.add_parser("purge-closed")
    purge.add_argument("spaces", nargs="+")
    assign = sub.add_parser("assign-history")
    for field in ("space", "source-main", "worker", "batch"):
        assign.add_argument("--" + field, required=True)
    sub.add_parser("place").add_argument("address")
    d = sub.add_parser("dispatch")
    role = d.add_mutually_exclusive_group(required=True)
    role.add_argument("--profile")
    role.add_argument("--worker")
    d.add_argument("--profile-version", type=int, help="profile version verified for this brief")
    d.add_argument("--keep-launch", action="store_true")
    for name in ("batch", "cwd", "task"):
        d.add_argument("--" + name, required=True)
    d.add_argument("--delivery", choices=["argv", "send"], help="pass the first task at launch or send it once ready")
    d.add_argument("--resume")
    d.add_argument("argv", nargs=argparse.REMAINDER)
    for name in ("reply", "review", "deliver"):
        s = sub.add_parser(name)
        for arg in ("address", "batch"):
            s.add_argument(arg)
        if name == "review":
            s.add_argument("decision", choices=["pass", "rework"])
        if name != "deliver":
            s.add_argument("text")
    sub.add_parser("profiles")
    save = sub.add_parser("save-profile")
    save.add_argument("--id")
    save.add_argument("--version", type=int)
    for name in ("name", "duty", "agent", "launch"):
        save.add_argument("--" + name, required=True)
    remove = sub.add_parser("remove-profile")
    remove.add_argument("--id", required=True)
    remove.add_argument("--version", required=True, type=int)
    a = p.parse_args()
    config_action = a.action in {"profiles", "save-profile", "remove-profile"}
    scoped_list = a.action == "list" and (a.space or a.unassigned)
    if not a.main and not (config_action or scoped_list or a.action in {"migrate-history", "assign-history", "recorded-spaces", "purge-closed"}):
        p.error("Missing main terminal")
    if not APP_HOME.is_absolute() or DB.parent.is_symlink() or DB.is_symlink():
        p.error("Use an absolute Herdr home and a local Nexus data directory and ledger without symlinks.")
    DB.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(DB, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""create table if not exists profiles(
            id text primary key, name text not null, duty text not null, agent text not null,
            launch text not null, version integer not null default 1)""")
        if config_action:
            manage_profiles(db, a)
            return
        db.execute("""create table if not exists batches(main text, worker text, batch text, task text,
                    cwd text, title text, state text, address text, delivery text, note text,
                    primary key(main,worker,batch))""")
        db.execute("create table if not exists space_mains(space text primary key, main text unique not null)")
        fields = {"space": "text", "created_at": "integer", "program": "text", "snapshot": "text",
                  "start_argv": "text", "launch_pid": "integer", "unsent": "integer"}
        def columns():
            return {r["name"] for r in db.execute("pragma table_info(batches)")}
        if fields.keys() - columns():
            db.execute("begin immediate")
            for name in fields.keys() - columns():
                db.execute(f"alter table batches add column {name} {fields[name]}")
            db.commit()
        db.execute("create index if not exists batches_space on batches(space)")
        # The panel checks for late legacy writes on every refresh.
        db.execute("create index if not exists batches_state on batches(state)")
        migrate_batch_states(db)
        if a.action == "register":
            register(db, a.main)
        elif a.action == "migrate-history":
            migrate_history(db)
        elif a.action == "recorded-spaces":
            rows = db.execute("select space from space_mains union select space from batches where space is not null")
            print(json.dumps([row["space"] for row in rows]))
        elif a.action == "purge-closed":
            # The mod supplies only IDs missing from a ready local layout. Recheck
            # with the running window before deleting these specific IDs together.
            topology = command("herdr-app", "ls")["spaces"]
            present = {space["id"] for space in topology}
            closed = [(s,) for s in set(a.spaces) - present if s and "/" not in s]
            db.executemany("delete from batches where space=?", closed)
            db.executemany("delete from space_mains where space=?", closed)
        elif a.action == "assign-history":
            spaces = command("herdr-app", "ls")["spaces"]
            if not any(s["id"] == a.space for s in spaces):
                raise ValueError("找不到目标 Space ID。")
            changed = db.execute("""update batches set space=? where space is null
                                    and main=? and worker=? and batch=?""",
                                 (a.space, a.source_main, a.worker, a.batch))
            if changed.rowcount != 1:
                raise ValueError("找不到这条未归属批次。")
        elif a.action == "dispatch":
            dispatch(db, a)
        elif a.action == "place":
            place(a.main, a.address)
            db.execute("update batches set note=null where main=? and address=? and note like '已派发，窗格放置待核实%'", (a.main, a.address))
        elif a.action == "list":
            if a.unassigned:
                rows = db.execute("select * from batches where space is null order by rowid desc")
            elif a.space:
                rows = db.execute("select * from batches where space=? order by rowid desc", (a.space,))
            else:
                rows = db.execute("select * from batches where main=? order by rowid desc", (a.main,))
            print(json.dumps(list(timeline(rows)), ensure_ascii=False))
        else:
            key = (a.main, a.address, a.batch)
            if a.action != "deliver":
                db.execute("begin immediate")
            row = db.execute("select rowid,* from batches where main=? and address=? order by rowid desc limit 1",
                             key[:2]).fetchone()
            if not row and a.action == "reply" and db.execute(
                    """select 1 from batches where main=? and batch=? and address is null
                       and state in ('dispatching','dispatch_failed')""", (a.main, a.batch)).fetchone():
                # A fresh argv launch can receive its task before we persist its address.
                terminal = command("hc", "get", a.address, "--json")
                row = db.execute("""select rowid,* from batches where main=? and worker=? and batch=?
                                    and address is null and state in ('dispatching','dispatch_failed')""",
                                 (a.main, terminal["labels"].get("worker"), a.batch)).fetchone()
                if row:
                    check_launch(terminal, row, a.batch)
                    db.execute("update batches set address=?, launch_pid=? where rowid=?",
                               (a.address, terminal.get("pid"), row["rowid"]))
            if not row or row["batch"] != a.batch:
                raise ValueError("Stale or unknown batch")
            if a.action == "deliver":
                deliver(db, row)
                return
            if a.action == "review":
                if row["state"] != "awaiting_review" or not a.text.strip():
                    raise ValueError("Expected a delivered batch and review conclusion")
                state = "approved" if a.decision == "pass" else "needs_revision"
                field = "note"
            else:
                marker = re.fullmatch(r"\[WORKER_(COMPLETE|QUESTION|BLOCKED)\] batch=(\S+) (.+)", a.text)
                if not marker or marker[2] != a.batch or row["state"] not in {"dispatched", "dispatch_failed", "dispatching"}:
                    raise ValueError("Invalid sentinel or batch state")
                if row["unsent"]:
                    raise ValueError("任务尚未发送，不能登记回执。")
                if row["state"] in {"dispatching", "dispatch_failed"} and row["address"]:
                    check_launch(command("hc", "get", a.address, "--json"), row, a.batch)
                if marker[1] == "COMPLETE" and not re.fullmatch(r"report=/\S.*", marker[3]):
                    raise ValueError("Expected absolute report path")
                if marker[1] == "COMPLETE":
                    report = Path(marker[3][len("report="):])
                    if not report.is_file() or not report.stat().st_size:
                        raise ValueError("报告须为本机存在且非空的文件。")
                state = {"COMPLETE":"awaiting_review", "QUESTION":"needs_input", "BLOCKED":"blocked"}[marker[1]]
                field = "delivery"
            db.execute(f"update batches set state=?, {field}=?, unsent=0 where rowid=?", (state, a.text, row["rowid"]))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit(str(error))
