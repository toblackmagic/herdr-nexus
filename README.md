# Herdr Nexus

English · [简体中文](README.zh-CN.md)

**Configure multiple Workers once, then coordinate them with the included orchestration skill.** Give each Worker a role, a local coding agent, and a launch command. Your lead agent can assign independent tasks in parallel, collect reports, and send revisions back to the same Worker. You can follow each batch in one [Herdr](https://herdr.dev/) Space.

![Herdr Nexus showing a lead terminal, three Workers, and batches in progress, awaiting review, and approved](preview.png)

## How the pieces work together

Imagine a release review. One Worker checks the API contract, another reviews navigation, and a third tests the first launch. They can use different agents, or the same agent with different model settings.

1. **Define the roles.** Open **Task Batches** using the icon beside `+`. Click the **Configure Workers** gear to create reusable Worker profiles. Each stores a name, responsibilities, an installed agent, and its launch command.
2. **Ask the lead agent to coordinate.** The [Nexus skill](skills/herdr-nexus/SKILL.md) explains how to choose profiles, write scoped task briefs, dispatch work, and check the results. The lead stays in `master`. Workers open in `workers-01` and subsequent tabs, up to four terminals per tab.
3. **Review each batch.** Open a brief or report, jump to the live terminal, or ask the lead to request a revision. A follow-up gets a new batch number, so the earlier report and review remain visible.

![Three reusable Worker profiles in the settings dialog](docs/workers.png)

The screenshots use local demo processes. A fresh installation starts with an empty profile list. The panel, profile editor, and skill instructions are in English. Worker names, responsibilities, commands, and reports appear as entered.

## Install

Open Herdr at least once. Check that `herdr-app`, `hc`, and `python3` are on your PATH. Python needs the standard `sqlite3` and `fcntl` modules. Git supplies branch and worktree information. Install and authenticate the coding agents you want to use.

Tested on macOS with Herdr App 0.1.21, hc 0.1.23, and Python 3.14. Linux is unverified. Worker orchestration requires a local POSIX environment with shared file paths.

```sh
git clone https://github.com/toblackmagic/herdr-nexus.git
cd herdr-nexus
./install.sh --dry-run
```

Read [the Gallery recipe](RECIPE.md) and the code before installing. Herdr mods can run local programs and read files. The installer checks all eight modules and stops if a destination already exists.

```sh
./install.sh
herdr-app do layout.switch --name herdr-nexus
```

On macOS, use `./install.sh --shortcut` in place of `./install.sh` to add `⌘⇧B` for the batch panel if the binding is available. The default install leaves key bindings alone. The panel starts collapsed and remembers its last state.

## Try the skill

Open a lead agent in its own tab in a local Space. For Codex, follow `hc --skill` on your machine. Ask the lead to start with this prompt.

> Read ~/.config/herdr-app/herdr-nexus/SKILL.md. List my Worker profiles and the batches in this Space. Wait for my instructions before starting any Workers.

After creating two profiles named API reviewer and UI reviewer, try a scoped review.

> Use Herdr Nexus to dispatch two independent reviews in parallel. Have the API reviewer check the request examples in the docs and the UI reviewer check keyboard navigation. Give each a separate report path. Leave the project files unchanged. Verify the findings and record each review decision.

The skill guides the lead agent. The gear manages profiles and the panel displays results. The installer places the skill under the Herdr configuration directory. To enable discovery in an agent that supports skills, import [`skills/herdr-nexus/`](skills/herdr-nexus/) using that agent’s usual workflow.

## Local data and permissions

- Herdr uses `~/.config/herdr-app` by default. If you use a custom `HERDR_APP_HOME`, set it consistently for Herdr, the installer, and your lead agent.
- Nexus stores profiles, launch arguments, batches, and reviews in `herdr-nexus/batches.sqlite3` under that directory. Profiles are shared locally. Batches belong to a Space. Closing a local Space triggers cleanup of its batch records. Keep important reports separately.
- The helper uses `hc` to launch processes and deliver tasks. It uses `herdr-app` to place terminals. Opening a report reads the recorded local file. Use trusted commands and keep tokens out of launch arguments. Each agent uses its own credentials, permissions, network access, and billing.

## Uninstall or upgrade

Switch to another layout or quit Herdr, then run the following commands from the source folder.

```sh
./uninstall.sh --dry-run
./uninstall.sh
```

The uninstaller moves the installed files and local edits to `herdr-nexus/backup-*/`. It keeps the database and removes only a shortcut it added that still has the original binding. For an upgrade, install the new version after uninstalling the previous one.

## Development

```sh
python3 -B -m unittest discover -b -s tests
python3 -B scripts/package.py
```

Tests use temporary databases and simulated terminal responses. The package command writes `dist/herdr-nexus.tar.gz`. For desktop checks, see [Done when](RECIPE.md#done-when).

## License

[Apache License 2.0](LICENSE). See [NOTICE.md](NOTICE.md) for upstream code and icon credits.
