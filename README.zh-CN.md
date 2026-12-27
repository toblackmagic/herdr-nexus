# Herdr Nexus

[English](README.md) · 简体中文

为多个 Worker 分别配置职责、Agent 和启动命令，再通过配套的编排 Skill，让主会话按角色派发任务、查看交付、安排返修和验收。在同一个 [Herdr](https://herdr.dev/) Space 中，你可以从右侧任务批次面板直接跳转到对应的终端或查看报告。

![Herdr Nexus 演示窗口](preview.png)

图中使用本地演示进程和模拟任务。安装时会创建空数据库。使用真实模型需要自行安装和登录相应的 Agent。

## 安装

**适用环境**为本机 macOS 或 Linux。先安装 Herdr 桌面应用并打开一次，确保 `herdr-app`、`hc`、`python3` 位于 PATH。Python 需提供 `sqlite3` 和 `fcntl`。Spaces 的仓库和分支信息使用 Git。当前已在 macOS、Herdr App 0.1.21、hc 0.1.23、Python 3.14 上验证。Linux 尚待实机验证。

在项目根目录阅读 [RECIPE.md](RECIPE.md) 和模块代码后执行以下命令。预检只检查路径和依赖，正式安装会让 Herdr 检查八个模块。

```sh
./install.sh --dry-run
./install.sh
herdr-app do layout.switch --name herdr-nexus
```

- 如果需要 macOS 的 `⌘⇧B`，首次安装时将第二条命令换成 `./install.sh --shortcut`。已有同名绑定时会保留原设置。默认安装不修改快捷键。
- 安装目录默认是 `~/.config/herdr-app`。如果使用自定义目录，启动 Herdr、运行安装器和编排命令时需使用同一个 `HERDR_APP_HOME`。
- 同名模块或布局已存在时，安装会停止并列出冲突项。请保留已有配置。旧版手工安装的 Nexus 不会被覆盖，也不会自动导入原来的角色或批次。

## 第一次使用

1. 点击右上角 `+` 后面的右栏图标。`Task Batches` 面板首次默认收起，之后遵循 Herdr 保存的展开状态和宽度。
2. 点击面板右侧的齿轮打开 `Configure Workers`，为本机已安装的 Agent 添加角色名称、职责和启动命令。一个 Agent 可对应多个角色。启动命令按参数拆分，使用可执行文件或其绝对路径。
3. 在本地 Space 中打开一个独占标签页的主会话。若使用 Codex，按本机 `hc --skill` 的指引启动。把下面的提示交给主会话，按项目需要调整工作范围。

> 阅读 ~/.config/herdr-app/herdr-nexus/SKILL.md，列出当前 Space 的批次和本机 Worker 配置。先不要启动 Worker。

确认角色和任务范围后，可以继续指定工作。

> 用 Herdr Nexus 派发一个只读审查批次，检查这个项目的安装说明。Worker 只写独立报告，不修改项目文件。收回报告后核对结果并登记验收结论。

主会话执行派发、登记回执和验收。右栏负责查看进度、打开任务单或报告、跳转到终端。齿轮负责管理 Worker 配置。详见 [英文编排说明](skills/herdr-nexus/SKILL.md)。

![Worker 配置窗口](docs/workers.png)

## 文件与访问范围

- 安装器复制 `layouts/herdr-nexus.*`、八个 `mods/nexus-*` 模块、编排说明和来源声明。它不会在其他 Agent 的全局目录中安装技能。若要自动发现技能，可按所用 Agent 的说明导入 `skills/herdr-nexus/`。
- Worker 角色、启动参数、批次和验收记录存放在 `$HERDR_APP_HOME/herdr-nexus/batches.sqlite3`。角色在本机共享，批次按 Space 展示。关闭本机 Space 后，Agents 模块会核对并清理对应批次。重要报告请另行保存。
- 查看任务单或报告时会根据记录读取本机文件。编排使用 `hc` 启动命令并发送任务，使用 `herdr-app` 调整标签页和分屏。只配置受信任的命令。密钥和令牌应由 Agent 自己管理，避免写入启动参数或任务单。
- 主会话与 Worker 需要能读取相同的绝对路径。当前编排针对本机终端。Agent 自身的网络访问、计费、权限审批取决于该程序和用户配置。

## 卸载和更新

先切换到其他布局，或退出 Herdr。再在本项目根目录运行以下命令。

```sh
./uninstall.sh --dry-run
./uninstall.sh
```

卸载器仅处理带有本安装器记录的版本。原模块、布局和本地修改会移至 `herdr-nexus/backup-*/`，数据库保留在原处。安装器添加且用户未修改的快捷键会被移除。更新时，卸载后在新版本目录重新安装即可。

## 验证

```sh
python3 -B -m unittest discover -b -s tests
herdr-app status
```

自动化测试使用隔离数据库和模拟终端响应。验证实际界面时，在 Herdr 打开 Nexus，按 [RECIPE.md 的验收清单](RECIPE.md#done-when) 检查。执行 `python3 -B scripts/package.py` 可在 `dist/` 生成独立安装包。项目采用 [Apache 2.0](LICENSE) 许可。上游代码和图标来源见 [NOTICE.md](NOTICE.md)。
