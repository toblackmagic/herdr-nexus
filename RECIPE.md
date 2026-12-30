# Herdr Nexus

Configure multiple Workers in Herdr and coordinate them with the included orchestration skill. Give each Worker a role, a coding agent, and a launch command. Your lead agent can assign independent tasks in parallel, review reports, and send revisions back to the same Worker. Follow each batch in the right panel and jump to its terminal without leaving the Space.

![Herdr Nexus](preview.png)

## What you see

- **Left sidebar.** A 268px column starts with a 46px bar for the brand, search, and sidebar toggle. Spaces and Agents share the remaining height above a 69px footer with settings and machine controls. The narrow view uses a 76px rail on macOS and 44px elsewhere.
- **Workspace.** A 42px tab bar sits above the terminals. Each pane has a 30px header, 10px corners, and a 1px cyan focus border. Allow 8px around the content and between panes. The 28px status bar shows the machine, Git branch, and agent counts.
- **Task Batches.** The layers icon and label beside the plus button show batches in the same right sidebar as Files and Changes. Its 36px header matches the left sidebar, with a layers icon, a 13px semibold title, and a gear. The gear opens Configure Workers. Below it, a progress strip summarizes up to 24 recent batches. Each card shows the task, Worker, batch number, time, and status.
- **Worker profiles.** The gear opens a 540 × 530px dialog for defining reusable roles. For example, an API reviewer and a UI reviewer can share one coding agent with different launch options.
- **Color.** Dark mode pairs a #0e141b background with #153745 for selection and #65e2f5 for emphasis. Light mode uses #daf4fa and #006c85 over the Herdr theme. Keep the user's terminal font and ANSI colors.

## How it behaves

1. Select a Space, tab, or agent to focus it. Scroll over tabs to switch, double-click to rename, and drag to reorder. Group agents by priority or Space, pin them, or fold a lead's children. Working agents pulse cyan, blocked agents show amber, completed agents show green, and idle agents have a hollow dot.
2. Start with the right sidebar collapsed. Click Task Batches, Files, or Changes to show that content and highlight its button. Click the active button again to close the sidebar. The column starts at 368px and resizes from 280px to 900px. Restore the selected panel or closed state when returning to a Space.
3. Use the gear to add, edit, delete, or reorder Worker profiles. Each profile stores a name, responsibilities, an installed agent, and a launch command. Saved profiles are available across local Spaces. Editing a profile preserves the details recorded for previous batches.
4. Ask the lead agent to follow the skill and assign work by role. It registers its own terminal, prepares separate task briefs, and dispatches independent tasks in parallel. The lead keeps its own tab. Workers share separate tabs with up to four terminals each.
5. The panel refreshes every three seconds. Select a card to read a brief or report, or focus the live terminal. The lead checks the report and records approval or requests a revision. A follow-up starts a new batch on the same eligible Worker. Earlier results remain in collapsible history. Unresolved work without a live terminal has a separate section. Switching Spaces clears the selection and ignores stale responses.

## Built from

Use `layouts/herdr-nexus.json` and its SVG preview. The root row contains `sidebar` and `work`. The workspace column contains `tabs`, `work-body`, and `status`. The body row holds the active tab and `panel`, where `panel-body` stacks Task Batches with Herdr's `files` and `changes`.

| Native GPUI mod | Role |
| --- | --- |
| `nexus-workspace-chrome` | Brand and sidebar controls at the top, footer actions with `footer: true` |
| `nexus-spaces` | Spaces, machines, Git branches, and worktrees |
| `nexus-worker-agents` | Lead and Worker tree, statuses, and cleanup for closed local Spaces |
| `nexus-tabs` | Tab navigation, new tab menu, and buttons that select a `panel-body` child or close the right sidebar |
| `nexus-pane` | Pane title, zoom, split, and close buttons |
| `nexus-workspace-status` | Machine, branch, and agent counts |
| `nexus-orchestrate` | Batch list and details with `title: "Task Batches"` and `header: "nexus"` |
| `nexus-dispatch` | Worker profile dialog opened by the gear |

Use `spaces()`, `agents()`, `terminals()`, `panes()`, `layout()`, `theme()`, and `settings()` for state. Handle actions with `run()`, `openOverlay()`, and `setShared()`. Keep Herdr's built-in `new-menu`, `menu`, `machine-add`, `picker`, and program icons. Preserve the bundled SVGs and their module paths.

The Spaces mod calls Git and `hc` and uses `watchFolder`. Worker mods call the local Python helper `mods/nexus-orchestrate/batches.py` via `exec`. Opening a document calls `readTextFile` on its recorded path. The [orchestration skill](skills/herdr-nexus/SKILL.md) guides the lead through registration, dispatch, replies, review, and recovery. The helper uses `hc connect` to launch Workers and `herdr-app do` to keep the lead in `master` and place Workers in `workers-01` and subsequent tabs.

## Watch out

- Review the code and the target Herdr installation's `AGENTS.md`. Explain local program execution and file access before following the [installation steps](README.md#install). Run `./install.sh --dry-run` and resolve conflicts before installing.
- Use `./install.sh` to install the layout, modules, skill and license files together. Activate the layout with `herdr-app do layout.switch --name herdr-nexus`. Ask the lead to read `herdr-nexus/SKILL.md` under the Herdr configuration directory.
- The panel, profile dialog, and skill instructions use English. Preserve user-entered names, responsibilities, commands, and reports in their original language. A new installation has no profiles. Configure trusted local commands and keep credentials out of arguments. Agents use their own network access, permissions, and billing.
- Use a local POSIX environment with Herdr App, `hc`, Git, and Python 3 with SQLite and `fcntl`. The lead and Workers need access to the same paths. Profiles and batch records live in `herdr-nexus/batches.sqlite3` under the Herdr configuration directory. Closing a local Space triggers cleanup of its batch records. Keep important reports separately.

## Done when

1. On a clean installation all eight mods pass Herdr's checks and the layout opens without errors.
2. The right sidebar starts hidden. Open Task Batches, then switch to Files and Changes. The sidebar keeps its width and displays one panel at a time. Click the active button to close it. Resize and reopen it, then switch Spaces and back to verify the saved width and panel choice.
3. Save a local Worker profile and reopen the gear dialog. A second Space sees the same profile and has its own batch list.
4. With three local test Workers, the lead occupies its own tab and the next tab contains three Worker terminals. Leave one batch running, submit a report for another, and approve the third. The panel distinguishes all three and opens the corresponding reports and live terminals.
5. In an isolated home, switch to a different layout, upgrade, roll back and uninstall. Existing layouts, unrelated shortcuts, and saved Worker profiles survive.
