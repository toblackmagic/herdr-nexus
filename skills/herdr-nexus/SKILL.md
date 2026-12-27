---
name: herdr-nexus
description: Coordinate multiple Workers in a local Herdr Nexus Space. Use this skill when the user asks to list Worker profiles, check Task Batches, delegate work by role, run parallel reviews, resume a Worker, verify a report, request revisions, or recover an interrupted batch in Herdr.
license: Apache-2.0
compatibility: Requires Herdr Nexus, Herdr App, hc, and Python 3 with sqlite3 and fcntl on a local POSIX system. The lead and Workers need access to the same absolute paths.
---

# Herdr Nexus

The lead agent owns the plan, assigns each task to a Worker, verifies the results, and reports back to the user. A **profile** describes a reusable role and launch command. A **Worker** is a running terminal. A **batch** is one assignment with its own brief, receipt, and review.

## Inspect the current Space

Use the same `HERDR_APP_HOME` as the running Herdr window. Check the local instructions and the user's scope before delegating. Workers use the selected agent's credentials, permissions, and resources.

```sh
nexus_home="${HERDR_APP_HOME:-$HOME/.config/herdr-app}"
batchctl="$nexus_home/mods/nexus-orchestrate/batches.py"
herdr-app status
herdr-app ls
hc server status
python3 "$batchctl" profiles
```

Set `space` to the target Space ID from `herdr-app ls`. Read the batches in that Space.

```sh
python3 "$batchctl" list --space "$space"
```

For a status request, stop here and summarize the relevant profiles, work in progress, pending decisions, and reports. Leave profiles, terminals, layout, and reviews unchanged. The first query can initialize an empty local database.

Profiles are shared across local Spaces. The **Task Batches** panel shows the selected Space. Open it with the sidebar icon beside `+`. The **Configure Workers** gear manages roles. If a role is missing, explain which responsibility or launch command is needed. Only create or change profiles when the user requests it. Keep secrets out of launch arguments because the helper records them.

## Identify and register the lead

Use `herdr-app` for the window and `hc` for terminal processes and messages. Match the current conversation to a local terminal by its program, project directory, and pane. Focus and `HC_TERMINAL_ID` are hints. If multiple terminals match, ask the user to identify the lead. Set `main` to its terminal address.

```sh
hc get "$main" --json
```

Check that the lead is live and has its own tab. For Codex sessions launched through `hc`, follow the local `hc --skill` guidance for `--no-daemon`. Preserve unrelated panes and resolve ambiguous ownership of an existing `master` tab before registering.

Register on the first delegation or when changing leads. Registration labels the terminal `role=main`, renames its tab to `master`, and may move its existing Workers to their own tabs. The command prints the Space ID.

```sh
space=$(python3 "$batchctl" --main "$main" register)
```

## Plan work by role

1. Choose a profile from `profiles` by its responsibilities, installed agent, and launch command. Keep the requested agent and model. Use the returned `id` as `profile_id`.
2. Split the task into independently verifiable batches. Run tasks in parallel when their edits and shared resources do not conflict. Assign a single owner to a shared interface, port, simulator, or build directory. Wait for prerequisite work to pass review before dispatching dependent work.
3. Give each batch a fresh number such as `01-api` or `02-ui`. Record the lead, profile, project path, terminal address, and batch number. The same role can have several live terminals. Address each one by its `hc` terminal address.
4. Write a separate Markdown brief for each batch. Use a private directory accessible to both processes. Keep any reports that must survive cleanup in a user-approved persistent location.

```sh
project=$(git rev-parse --show-toplevel)
job=$(mktemp -d "${TMPDIR:-/tmp}/herdr-nexus.XXXXXX")
```

For a project outside Git, set `project` to the verified absolute working directory. In a shared checkout, record pre-existing changes and which files each Worker may edit. Preserve the user's work, including uncommitted changes and stashes.

### Example brief

Write the brief to `"$job/01-api.md"`. Replace the sample paths and checks with real ones before dispatch. The first level-one heading becomes the card title.

```markdown
# Check the API contract

Review the examples in /workspace/project/docs/api.md against
/workspace/project/api/schema.json. Read only these two project files.
Write only /workspace/review/01-api-report.md. Leave the checkout unchanged.

Check every required response field and its type. List discrepancies
with file and line references. Include your checks, results, evidence,
and anything you could not verify. Stop if a required input is missing.

End your reply with one of these lines using the actual result.
[WORKER_COMPLETE] batch=01-api report=/workspace/review/01-api-report.md
[WORKER_QUESTION] batch=01-api <question>
[WORKER_BLOCKED] batch=01-api <reason>
```

For implementation work, include allowed write paths, the starting state, dependencies, acceptance criteria, verification commands, and the report path. Each Worker reads its own brief first. Keep delegation, commits, publication, deployment, and credential changes within the user's authorization.

## Dispatch and track

Set `profile_id` to the chosen ID. Dispatch only after the brief exists. A successful command prints the new terminal address. Keep it as `worker`.

```sh
worker=$(python3 "$batchctl" --main "$main" dispatch \
  --profile "$profile_id" --batch 01-api --cwd "$project" \
  --task "$job/01-api.md")
hc get "$worker" --json
```

If dispatch fails, inspect the batch and terminal before retrying. A task may already have reached the Worker. For agents that need a ready interactive session before receiving a task, add `--delivery send` to the initial dispatch.

The helper launches a child through `hc connect` and uses `terminal.keep` to place it in the same Space. The lead stays in `master`. Worker tabs start at `workers-01` and hold up to four terminals each. For parallel work, retain a separate address and report path for each batch.

## Wait for receipts

Wait for a specific Worker or for the next event from any child. Choose the relevant wait command. Use the terminal address from the event to inspect the latest turn.

```sh
hc wait "$worker" --timeout 900 --json
hc wait "$main" --children any --timeout 900 --json
hc read "$worker" --lines 200
```

A timeout, a notification, or an idle terminal can prompt an inspection. Verify the actual receipt before recording an outcome. Check the parent, role, batch label, terminal address, working directory, and latest turn. When a program reports no status, check the screen and report, or use `hc wait` with `--output` for a new, distinctive line. Preserve any approval prompt and the user's unsent input.

### Worker protocol

Work within the brief. Write a nonempty report to the agreed absolute path. Cover the deliverables, environment and inputs, checks and actual results, supporting evidence, and anything left unverified. For a decision or blocker, explain its impact and the available options.

Finish the turn with exactly one unquoted line. Substitute the current batch number and actual report path, question, or blocker. Send no trailing text.

```text
[WORKER_COMPLETE] batch=01-api report=/absolute/path/to/report.md
[WORKER_QUESTION] batch=01-api <question>
[WORKER_BLOCKED] batch=01-api <reason>
```

## Record and review

Set `receipt` to the verified final line exactly as received. Check that a completed report is within the agreed scope and exists locally before opening it. Record the receipt against the correct Worker and batch.

```sh
python3 "$batchctl" --main "$main" reply "$worker" 01-api "$receipt"
```

A completion receipt puts the batch in **Awaiting review**. Compare the report with the brief, inspect the actual changes and evidence, and independently run the relevant checks. Set `decision` to `pass` or `rework`. Set `conclusion` to the specific finding, supporting evidence, and any requested changes.

```sh
python3 "$batchctl" --main "$main" review "$worker" 01-api "$decision" "$conclusion"
python3 "$batchctl" list --space "$space"
```

Release dependent work only after approval. For **Needs input** or **Blocked**, resolve the question or obstacle before preparing a follow-up. The panel lets the user open the brief or report and jump to a live terminal.

## Continue or recover work

**Follow-ups and revisions.** Write a new brief with the previous batch number, decision, outstanding work, and updated baseline. Verify that the original terminal is still live and available, with the same lead, role, project, and foreground program. Use a fresh batch number. The previous report and review remain in history.

```sh
python3 "$batchctl" --main "$main" dispatch \
  --profile "$profile_id" --batch 02-api --cwd "$project" \
  --task "$job/02-api.md" --resume "$worker"
```

**Changed agent or context.** Use a new terminal for a different launch command, a new model, or uncertain ownership. Pass `--keep-launch` only when the user wants to keep the previous launch settings on a resumed Worker. Before changing sessions, save the handoff, evidence, pending questions, and edit ownership. Preserve active work and user drafts.

**Interrupted dispatch.** Inspect the latest batch, terminal, and report first. If the Worker received the task but the pane is missing, restore its placement. If a reply already arrived, verify and record it with the original identifiers.

```sh
python3 "$batchctl" --main "$main" place "$worker"
```

**Unsent first task.** Use `deliver` only after the helper has recorded that the first task was never sent and the original terminal is ready. An ambiguous timeout requires investigation. Sending the task twice can duplicate work.

```sh
python3 "$batchctl" --main "$main" deliver "$worker" 01-api
```

**Changed lead.** Use `list --space` to find the original `main`, `address`, and `batch`. Record outstanding replies and reviews against the original lead. Register the new lead for new work. A closed local Space can lose its batch records during cleanup, so keep important reports separately.

Finish with a short summary of each batch, the review decision, evidence locations, any remaining gaps, and next steps. Preserve existing terminals, checkouts, and user changes.
