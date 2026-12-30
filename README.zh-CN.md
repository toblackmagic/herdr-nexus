# Herdr Nexus

[English](README.md) · 简体中文

**在 [Herdr](https://herdr.dev/) 里配置一次 Worker，多个项目共用。** 为每个 Worker 设置角色、Agent 和启动命令，主会话就能按照配套的[编排技能](skills/herdr-nexus/SKILL.md)分派任务、核对报告并安排返修。

![Herdr Nexus 中的三个 Worker，右栏分别显示执行中、待验收和已通过的任务](preview.png)

## 主要功能

- **复用角色。** 不同职责可使用不同 Agent，也可以为同一个 Agent 设置多套启动参数。
- **并行工作。** 主会话独占一个页签，每个 Worker 页签最多容纳四个终端。
- **按 Space 验收。** 在 **Task Batches** 面板查看任务单、报告和验收结论，或跳转到相应终端。返修会创建新批次，方便回看原报告。

## 环境要求

先打开一次 Herdr App，确保 PATH 中有 `herdr-app`、`hc`、Git 和带有 `sqlite3`、`fcntl` 模块的 Python 3。安装并登录要使用的编程 Agent。主会话和 Worker 需要能访问相同的本地文件路径。

已在 macOS、Herdr App 0.1.21、hc 0.1.23 和 Python 3.14 上验证。Linux 尚未实机验证。

## 安装

Herdr 模块可以执行本地程序和读取文件。安装前请查看 [Gallery 配方](RECIPE.md)和代码。默认配置目录为 `~/.config/herdr-app`。若设置了 `HERDR_APP_HOME`，请确保 Herdr、安装器和 Agent 使用同一个绝对路径。

从[最新发行版](https://github.com/toblackmagic/herdr-nexus/releases/latest)下载并解压 `herdr-nexus.tar.gz`，从 `cd herdr-nexus` 开始执行。也可以从第一条命令开始，克隆最新源码。

```sh
git clone https://github.com/toblackmagic/herdr-nexus.git
cd herdr-nexus
./install.sh --dry-run
./install.sh
herdr-app do layout.switch --name herdr-nexus
```

预检会检查依赖和路径冲突。安装器会检查全部八个模块，发现目标路径已被占用时停止安装。已安装的用户请参阅[升级与卸载](#升级与卸载)。

## 快速开始

1. 点击页签栏的 **Task Batches**。它与 **Files**、**Changes** 共用右侧栏，再点一次当前按钮即可关闭。右栏共用一个宽度，并按 Space 记住所选面板。
2. 点击齿轮进入 **Configure Workers**。添加 **Setup reviewer** 和 **Link reviewer** 两个角色，职责分别填写检查安装说明和检查文档链接。为每个角色选择已安装的 Agent，核对启动命令并保存。
3. 在本机 Space 中为主会话单独打开一个页签，在刚克隆的仓库里启动主 Agent。使用 Codex 时可先查看 `hc --skill` 的启动说明。先让主会话核对配置。

> 阅读 ~/.config/herdr-app/herdr-nexus/SKILL.md，列出我的 Worker 配置和当前 Space 的批次。等待我的指示，先不要启动 Worker。

接着可以在本仓库试一次只读审查。

> 用 Herdr Nexus 并行派发两项审查。请 Setup reviewer 对照安装器选项检查 README.md 的安装步骤，请 Link reviewer 检查 README.md 中的相对链接和图片。为每个角色指定独立的仓库外报告路径，保持项目文件不变。核对两份报告，分别登记验收结论。

![Configure Workers 中的示例角色](docs/workers.png)

截图使用演示角色和模拟任务。全新安装后角色列表为空。界面和编排技能使用英文，角色名称、职责和报告保留你输入的语言。

## 工作方式

主会话按照已安装的[编排技能](skills/herdr-nexus/SKILL.md)选择角色、编写任务单、派发任务并验收。主会话留在 `master` 页签，Worker 从 `workers-01` 开始分组。右侧面板显示进度，并提供终端和报告入口。

安装完成后，Nexus 可以脱离源码仓库运行。任何项目的主会话都能读取已安装的技能文件。若需要自动发现技能，可用 Agent 的技能管理工具导入 [skills/herdr-nexus/](skills/herdr-nexus/)。安装器不会修改 Agent 设置。

## 本地数据与权限

- 角色、启动参数、批次及验收记录保存在 Herdr 配置目录下的 `herdr-nexus/batches.sqlite3`。使用同一配置目录的项目共用 Worker 配置和显示顺序。每个 Space 有独立的批次历史。
- 关闭本地 Space 会触发对应批次记录的清理。重要报告请另行保存。打开任务单或报告时，面板会读取记录路径上的本地文件。
- Nexus 通过 `hc` 启动 Worker 并发送任务，通过 `herdr-app` 布置终端。只使用可信命令，避免把密钥写入启动参数或任务单。凭据、权限、网络访问和费用由各 Agent 及其配置决定。

## 升级与卸载

先完成在途任务和验收，备份本地数据并关闭 Nexus 弹窗。切换到不使用 Nexus 模块的布局（如 `main`），或退出 Herdr。

升级时，在新版本目录执行以下命令。

```sh
./install.sh --upgrade --dry-run
./install.sh --upgrade
```

安装器发现受管理的文件有改动时会停止。替换前会归档原程序，替换失败时恢复。需要回滚时，将 `upgrade-NAME` 换成升级输出的归档目录名，执行 `./install.sh --rollback upgrade-NAME --dry-run`，核对后去掉 `--dry-run` 再执行。升级和回滚都会保留当前数据库和偏好。完成后打开 Herdr，重新选择 Herdr Nexus。

0.2.0 移除了可选的 ⌘⇧B 快捷键。升级会清理由安装器添加且你未改动的旧绑定。若你曾手动添加，请在 `keys.json` 的 `layout:herdr-nexus` 中删除指向 `workers-panel` 的 `cmd-shift-b` 条目。

卸载前先解除其他布局对 Nexus 模块的引用。执行 `./uninstall.sh --dry-run`，确认后运行 `./uninstall.sh`。卸载会归档程序文件并保留数据库。

## 开发

```sh
python3 -B -m unittest discover -b -s tests
python3 -B scripts/package.py
```

测试使用隔离数据和模拟终端响应。安装 Node.js 可一并运行面板测试。打包命令生成 `dist/herdr-nexus.tar.gz`。实机验证步骤见 [Gallery 验收清单](RECIPE.md#done-when)。

发布时先在 [CHANGELOG.md](CHANGELOG.md) 添加对应的版本标题，再推送新的 `v主版本.次版本.修订号` 标签。GitHub Actions 会运行测试并发布安装包和 SHA-256 校验文件。

## 许可

[Apache License 2.0](LICENSE)。上游代码和图标来源见 [NOTICE.md](NOTICE.md)。
