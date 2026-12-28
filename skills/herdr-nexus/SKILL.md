---
name: herdr-nexus
description: Coordinate local Workers in Herdr App with Herdr Nexus and hc. Use to inspect Worker profiles and Task Batches, delegate work by role, run parallel reviews, collect reports, request revisions or recover interrupted assignments.
license: Apache-2.0
compatibility: Requires an installed Herdr Nexus layout, a running local Herdr App and hc core, and POSIX Python 3 with sqlite3 and fcntl. The lead and Workers need access to the same absolute paths.
---

# Herdr Nexus

A **profile** defines a role, responsibilities, agent and launch command. A **Worker** is a terminal running that agent. A **batch** tracks one assignment, its brief, receipt and review.

- **Worker receiving `[TASK_DISPATCH]`** — Read the named brief by itself first. Follow the [Worker protocol](#worker-protocol).
- **Status or planning** — [Inspect the Space](#inspect-the-space), summarize relevant roles, outstanding work and decisions, then stop. Leave profiles, tabs, terminals and reviews unchanged.
- **Lead coordinating work** — Verify the target Space and roles, delegate independent work, review the results and report to the user. Check existing batches before [retrying](#continue-or-recover).

## Inspect the Space

Read the project instructions and the running Herdr configuration directory's `AGENTS.md` and optional `AGENTS.local.md`. Use the same absolute configuration directory as Herdr in every shell.

```sh
nexus_home="${HERDR_APP_HOME:-$HOME/.config/herdr-app}"
batchctl="$nexus_home/mods/nexus-orchestrate/batches.py"
herdr-app status
herdr-app ls
hc server status
python3 "$batchctl" dispatch --help
```

Check for errors. Locate the intended **local** Space by ID, tab and pane. Set `space` to that ID. Use this installed command in every project, even with the panel hidden. If it is missing or lacks `--profile-version`, check the installation before delegating.

```sh
python3 "$batchctl" profiles
python3 "$batchctl" list --space "$space"
```

Profiles are shared across local Spaces. The gear in **Task Batches** opens **Configure Workers**. Preserve the language of user-entered names, responsibilities, commands and reports. Omit secrets and unrelated records from summaries.

### Read the timeline

Results are newest first. Match `space`, `main` (lead terminal), `worker` (profile ID), `address` (Worker terminal) and `batch`.

| State | Panel label | Lead action |
| --- | --- | --- |
| `dispatching` | Dispatching | Check whether launch or delivery finished |
| `dispatched` | Dispatched | Wait for a verified receipt |
| `needs_input` | Needs input | Answer the question in a new brief |
| `blocked` | Blocked | Resolve the obstacle within scope |
| `awaiting_review` | Awaiting review | Check the report and the work |
| `approved` | Approved | Release dependent work |
| `needs_revision` | Needs revision | Give the Worker a new batch with specific fixes |
| `dispatch_failed` | Dispatch failed | Check whether the task reached the terminal |
| `superseded` | Superseded | Consult the earlier record for context |

**Running** and **Blocked · Check terminal** reflect a matching live terminal. **Waiting for readiness**, **Unsent** and **Unsent · Check terminal** indicate pending delivery. Verify the actual turn and saved state before acting. A later delivered batch moves earlier work on that terminal into **History**. Check **No live terminal** for unresolved work.

## Prepare a delegation

1. Locate the lead using `herdr-app ls` and `hc get "$main" --json`. Set `main` to the verified terminal address. Match the conversation, working directory, live program and pane. Focus and `HC_TERMINAL_ID` can be stale. Ask if ownership remains ambiguous.
2. Give the lead a dedicated tab. Resolve any conflicting `master` ownership. On first delegation or a change of lead, register the terminal and compare the returned Space ID with `space`. Registration labels the lead, names its tab `master` and may move its Workers to separate tabs.

```sh
python3 "$batchctl" --main "$main" register
```

### Check the profile

- Read `profiles` before each dispatch, revision, retry or resume. Match the task to the saved duty. Set `profile_id` and `profile_version` from the same row. If no role fits, report the missing capability.
- Use `--profile` and `--profile-version` together. Preserve the full saved command, program, model, account, provider, reasoning level and permission mode. Never override a configured role or reuse a deleted role with `--worker`. Re-read the profile on a version conflict.
- Commands split into quoted arguments. Shell features require an explicit trusted wrapper. Keep secrets out of briefs and launch arguments. Consult `hc --skill` for local startup requirements such as Codex support for `--no-daemon`.
- For a broken command, verify the executable, error and equivalent syntax with the installed CLI. Within authorization, save a private copy and repair only the launch field with `save-profile`, the current ID, version and unchanged metadata. Verify in a fresh harmless session. If verification fails, revert only your edit with its matching version. Leave uncertain changes alone. Report the cause, redacted change and outcome.

### Write one brief per batch

Use the verified absolute project or worktree root as `project`. For a Git project, check the baseline and protect existing edits and stashes. Create a private directory for briefs and reports.

```sh
project=$(git rev-parse --show-toplevel)
git status --porcelain
git stash list
job=$(mktemp -d "${TMPDIR:-/tmp}/herdr-nexus.XXXXXX")
```

Choose a fresh batch ID matching `[0-9]{1,3}[a-z]?(?:-[a-z0-9_-]+)?`, such as `01-api`. Save the brief before dispatch. Its first level-one heading becomes the card title. Specify the profile ID, version and duty, allowed reads and writes, inputs, acceptance checks and absolute report path. Give parallel Workers disjoint writes and separate reports. Assign shared resources to one owner at a time. Wait for prerequisite approval.

Example brief for `$job/01-api.md`. Replace every placeholder with a verified value, including the absolute paths.

```markdown
# Check response fields

Batch 01-api. Use profile <id>, version <version> for API contract review.
Read only <project>/docs/api.md and <project>/api/schema.json.
Compare required response fields and types. Cite file and line numbers.
Write only <job>/01-api-report.md. Identify missing inputs or uncertainties.
```

## Dispatch and wait

```sh
worker=$(python3 "$batchctl" --main "$main" dispatch \
  --profile "$profile_id" --profile-version "$profile_version" \
  --batch 01-api --cwd "$project" --task "$job/01-api.md")
```

Check the exit status and returned address. Track each Worker separately. Submit independent briefs in order. The helper spaces launch and send requests at least two seconds apart across processes sharing a database. Workers can run in parallel. Tabs start at `workers-01` and hold up to four terminals each.

First delivery normally passes the task at launch. A direct `kimi` launch defaults to interactive delivery. Use `--delivery send` for other agents that must report readiness first.

**Check each new session before waiting**, including recovery launches. Repeat these checks on a blocked event.

```sh
hc get "$worker" --json
hc read "$worker" --lines 60
```

- Match parent, labels, PID, directory, foreground program, actual arguments (excluding the task envelope), snapshot, model and permission mode.
- Read the screen even if status is missing. Trust only the exact authorized project or worktree. Check each separate action against the user's authorization. Pause when a path or permission is unclear. Preserve the configured mode. For example, when Claude Code offers Enter to stay in Auto, avoid switching modes.
- Read again after each action. Respect drafts and pending approvals. On narrow panes, temporarily zoom to verify clipped choices or wrapped receipts, then restore the layout and lead focus.

Wait for a single Worker or the next child event. Use `all` instead of `any` for a group checkpoint. Timeouts are in seconds.

```sh
hc wait "$worker" --timeout 900 --json
hc wait "$main" --children any --timeout 900 --json
```

On timeout, check progress and continue waiting if needed. A notification, idle status or exit calls for inspection. Use `hc get "$worker" --json` and `hc read "$worker" --lines 200` to check the latest turn and report.

## Worker protocol

Read the brief first. Verify the target and scope. Stop and flag work outside your role. Leave commits, publishing, deployment, delegation and permission changes to the lead unless explicitly authorized.

For completion, write a nonempty report at the agreed path with deliverables, checks, evidence and gaps. For questions and blockers, explain the impact and available options. End your terminal reply with exactly one unquoted line using the actual batch and result.

```text
[WORKER_COMPLETE] batch=01-api report=/absolute/path/to/report.md
[WORKER_QUESTION] batch=01-api <question>
[WORKER_BLOCKED] batch=01-api <reason>
```

## Record and review

Set `receipt` to the verified final line from the Worker’s latest turn. Ignore examples, quoted prompts and old turns. For completion, confirm the exact report path is within scope and resolves to a nonempty regular file. Record the receipt once against the matching batch.

```sh
python3 "$batchctl" --main "$main" reply "$worker" 01-api "$receipt"
```

Only **Awaiting review** accepts a decision. Compare the report and actual work with the brief and baseline. Repeat relevant checks independently. Set `decision` to `pass` or `rework` and `conclusion` to evidence and any requested changes. Questions and blockers need a follow-up brief.

```sh
python3 "$batchctl" --main "$main" review "$worker" 01-api "$decision" "$conclusion"
python3 "$batchctl" list --space "$space"
```

## Continue or recover

**Follow-up or revision.** Verify the same lead, profile, project, foreground program and available terminal. Check for outstanding work, approvals and drafts. Use a new ID and brief covering the previous decision and updated baseline.

```sh
python3 "$batchctl" --main "$main" dispatch \
  --profile "$profile_id" --profile-version "$profile_version" \
  --batch 02-api --cwd "$project" --task "$job/02-api.md" --resume "$worker"
```

**Changed context.** Hand off evidence and edit ownership. Start a fresh session for a changed role name or duty, a different model, an exited Worker or uncertain identity. Use `--keep-launch` only when explicitly asked to retain the original launch for an unchanged role. In resumed snapshots, `version` identifies the reviewed profile and `launch_version` the running process.

**Interrupted dispatch.** Check the terminal, batch and report before retrying. If delivery succeeded but the pane is missing, use `place` alone. If a receipt already arrived, use `reply` with the original identifiers.

```sh
python3 "$batchctl" --main "$main" place "$worker"
```

**Unsent task.** A trust prompt or timeout alone cannot establish delivery. Use `deliver` only for `dispatch_failed` with `unsent=1` after checking the original terminal is ready and never received the task. Recheck profile ID, version, name, duty, agent and command against the snapshot. On deletion or change, preserve the failed record and reassess the task for a new session and batch.

```sh
python3 "$batchctl" --main "$main" deliver "$worker" 01-api
```

**Changed lead.** Find the original `main`, `address` and `batch` with `list --space`. Use the recorded lead for outstanding replies and reviews. Register the new lead for new assignments.

Report each decision, evidence, unresolved risks and remaining work. Preserve user terminals and drafts. Closing a local Space can remove its batch records. Save durable evidence separately.
