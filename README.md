# Herdr Nexus

English · [简体中文](README.zh-CN.md)

**Configure Workers once and use them across projects in [Herdr](https://herdr.dev/).** Give each Worker a role, a coding agent and a launch command. The included [skill](skills/herdr-nexus/SKILL.md) guides your lead agent through assigning tasks, checking reports and requesting revisions.

![Herdr Nexus with three Workers and a batch panel showing progress, pending review and approval](preview.png)

## Features

- **Reusable roles.** Assign different agents to different responsibilities, or use the same agent with different settings.
- **Parallel work.** The lead has its own tab. Each Worker tab holds up to four terminals.
- **Review by Space.** Open a task brief or report, jump to the terminal and follow each decision in **Task Batches**. A revision gets a new batch so the earlier report stays visible.

## Requirements

Open Herdr App once. Make sure `herdr-app`, `hc`, Git and Python 3 with `sqlite3` and `fcntl` are on your PATH. Install and sign in to the coding agents you want to use. The lead and Workers need access to the same local file paths.

Tested on macOS with Herdr App 0.1.21, hc 0.1.23 and Python 3.14. Linux is unverified.

## Install

Review the [Gallery recipe](RECIPE.md) and code before installing. Herdr modules can run local programs and read files. The default configuration directory is `~/.config/herdr-app`. If you set `HERDR_APP_HOME`, use the same absolute path for Herdr, the installer and your agents.

Extract `herdr-nexus.tar.gz` from the [latest release](https://github.com/toblackmagic/herdr-nexus/releases/latest) and start at `cd herdr-nexus`, or clone the repository for the latest source.

```sh
git clone https://github.com/toblackmagic/herdr-nexus.git
cd herdr-nexus
./install.sh --dry-run
./install.sh
herdr-app do layout.switch --name herdr-nexus
```

The preflight checks dependencies and conflicts. The installer checks all eight modules and stops if a destination is already in use. For an existing installation, see [Upgrade and uninstall](#upgrade-and-uninstall).

## Quick start

1. Click **Task Batches** in the tab bar. It shares a right sidebar with **Files** and **Changes**. Click the active button again to close the sidebar. The sidebar shares one width across Spaces and remembers each Space’s selected panel.
2. Click the gear to **Configure Workers**. Add two roles called **Setup reviewer** and **Link reviewer**. Give the first responsibility for installation instructions and the second for documentation links. Select an installed agent for each, check the launch command and save.
3. In a local Space, open your lead agent in its own tab in the cloned repository. For Codex, check the startup instructions in `hc --skill`. Ask the lead to check the setup first.

> Read ~/.config/herdr-app/herdr-nexus/SKILL.md. List my Worker profiles and the batches in this Space. Wait for my instructions before starting Workers.

Then try a read-only review in this repository.

> Use Herdr Nexus to run two reviews in parallel. Have Setup reviewer compare the installation steps in README.md with the installer options. Have Link reviewer check the relative links and images in README.md. Give each a separate report path outside the repository. Leave project files unchanged. Verify both reports and record each review decision.

![Example Worker profiles in Configure Workers](docs/workers.png)

The screenshots show demo roles and simulated tasks. A fresh installation starts with no profiles. The interface and skill use English. Names, responsibilities and reports keep the language you enter.

## How it works

The lead uses the installed [skill](skills/herdr-nexus/SKILL.md) to select profiles, write briefs, dispatch tasks and review results. It stays in `master` while Workers open in `workers-01` and subsequent tabs. The panel shows progress and links to terminals and reports.

Once installed, Nexus runs independently of this repository. You can give the lead the installed skill path in any project. For automatic discovery, import [skills/herdr-nexus/](skills/herdr-nexus/) using your agent’s skill manager. The installer leaves agent settings alone.

## Local data and permissions

- Profiles, launch arguments, batches and reviews live in `herdr-nexus/batches.sqlite3` under the Herdr configuration directory. Projects using that directory share Worker profiles and their display order. Each Space has its own batch history.
- Closing a local Space triggers cleanup of its batch records. Keep important reports separately. Opening a brief or report reads the file at its recorded path.
- Nexus uses `hc` to launch Workers and send tasks and `herdr-app` to arrange terminals. Use trusted commands and keep secrets out of launch arguments and briefs. Agents use their own credentials, permissions, network access and billing.

## Upgrade and uninstall

Finish pending tasks and reviews, back up local data and close Nexus dialogs. Switch to a layout without Nexus modules, such as `main`, or quit Herdr.

To upgrade, run these commands from the new release directory.

```sh
./install.sh --upgrade --dry-run
./install.sh --upgrade
```

The installer stops if managed files have changed. It archives the previous program and restores it if replacement fails. To roll back, run `./install.sh --rollback upgrade-NAME --dry-run` with the archive name printed during the upgrade. Repeat without `--dry-run` after checking the result. Upgrade and rollback keep your current database and preferences. Reopen Herdr if needed and select Herdr Nexus.

Version 0.2.0 retires the optional ⌘⇧B shortcut. Upgrade removes the old binding if the installer added it and you left it unchanged. If you added it by hand, remove the `cmd-shift-b` entry for `workers-panel` from `layout:herdr-nexus` in `keys.json`.

To uninstall, remove any references to Nexus modules from other layouts first. Run `./uninstall.sh --dry-run`, then `./uninstall.sh`. This archives the program files and keeps the database.

## Development

```sh
python3 -B -m unittest discover -b -s tests
python3 -B scripts/package.py
```

Tests use isolated data and simulated terminal responses. Install Node.js to include the panel tests. The build creates `dist/herdr-nexus.tar.gz`. For desktop checks, see the [Gallery checklist](RECIPE.md#done-when).

To publish a release, add a matching version heading to [CHANGELOG.md](CHANGELOG.md) and push a new `vMAJOR.MINOR.PATCH` tag. GitHub Actions runs the tests and publishes the archive and its SHA-256 checksum.

## License

[Apache License 2.0](LICENSE). See [NOTICE.md](NOTICE.md) for upstream code and icon credits.
