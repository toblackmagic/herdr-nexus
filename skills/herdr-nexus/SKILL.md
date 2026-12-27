---
name: herdr-nexus
license: Apache-2.0
description: 在 Herdr Nexus 中使用本机 Worker 配置，登记主会话，派发、续派、跟踪和验收任务批次。用户提到 Nexus 的 Worker 协作、任务批次、批次返修或恢复时使用。仅查看状态时保持只读。
compatibility: 本机 macOS 或 Linux，已安装 Herdr Nexus、Herdr App、hc 和 Python 3，主会话与 Worker 共享项目和任务单目录。
---

# Herdr Nexus 工作流程

## 确认用户目标和环境

用户只要求查看时，查询现有角色、批次或终端即可。仅在用户授权委派的范围内启动 Worker。启动会消耗用户所选 Agent 的资源。先确认本机项目的规则与允许操作，用户未授权的发布、推送和凭据修改交给用户决定。

在以下命令中，`nexus_home` 指正在使用的 Herdr 配置目录。用自定义目录启动 Herdr 时，主会话也需要导出同一个 `HERDR_APP_HOME`。

```sh
nexus_home="${HERDR_APP_HOME:-$HOME/.config/herdr-app}"
batchctl="$nexus_home/mods/nexus-orchestrate/batches.py"
herdr-app status
herdr-app ls
hc server status
python3 "$batchctl" profiles
```

按当前 Space ID 读取批次。首次查询会初始化本机空库。

```sh
python3 "$batchctl" list --space "$space"
```

若没有合适的角色，说明需要用户在任务批次面板点击齿轮，配置本机已有的 Agent、职责和启动命令。用户明确给出启动命令时也可用 `save-profile` 保存角色。命令参数会写入本地数据库，令牌与密码需由 Agent 自行管理。

## 登记本地主会话

用 `herdr-app ls` 和 `hc get "$main" --json` 核对主终端地址、工作目录及实际程序。`HC_TERMINAL_ID` 和窗口焦点只能作线索。不能唯一定位时先让用户确认。仅使用当前机器的本地 Space。

首次协作或切换主会话时，登记已确认的主终端。登记会给主终端设置 `role=main`，把当前标签页命名为 `master`，并可能把属于它的已有 Worker 移到 Worker 标签页。遇到其他窗格或已有同名页归属不清时，保留它们，交由用户确认。

```sh
space=$(python3 "$batchctl" --main "$main" register)
```

## 写任务单并派发

选择 `profiles` 返回的角色 ID 作为 `profile_id`。每个角色在同一主会话下使用新的批次号，如 `01-review`。用绝对路径指定项目或工作树、任务单及报告。确认两端均有权限访问同一路径。用私有临时目录存放每轮任务单，需长期留存的报告选用用户认可的持久目录。

```sh
project=$(git rev-parse --show-toplevel)
job=$(mktemp -d "${TMPDIR:-/tmp}/herdr-nexus.XXXXXX")
```

任务单第一行使用 Markdown 一级标题。写明目标、允许读取与修改的文件、已有改动、依赖、验收命令、预期结果、报告路径和下文回执格式。独立且写入范围互斥的任务可并行。依赖上游交付的工作等上游通过验收后再派发。

```sh
python3 "$batchctl" --main "$main" dispatch --profile "$profile_id" \
  --batch 01-review --cwd "$project" --task "$job/01-review.md"
```

成功时输出 Worker 终端地址。脚本通过 `hc` 启动子终端，用 Herdr 的 `terminal.keep` 放入同一 Space 的 `workers-01` 等标签页，每页最多四个 Worker。记录地址作为 `worker`。对需要先等待交互界面的命令，在首次派发时使用 `--delivery send`。

## 等待和登记回执

```sh
hc wait "$worker" --timeout 900 --json
hc read "$worker" --lines 60
```

多个子终端可用 `hc wait "$main" --children any --timeout 900 --json`。超时后检查是否仍在运行。核对父终端、角色、批次号、终端地址和当前回合，避免把旧输出当成新回执。审批阻塞时保留原始审批流程。

Worker 先读取任务单，在其范围内完成工作。报告写清交付、环境、验证结果、证据路径和未解决问题。回复末行只包含以下一种实际回执，使用真实值代替示例。

```text
[WORKER_COMPLETE] batch=01-review report=/absolute/path/report.md
[WORKER_QUESTION] batch=01-review 需要确认的问题
[WORKER_BLOCKED] batch=01-review 阻塞原因
```

主会话将核实过的回执原文赋给 `receipt`。报告需位于允许读取的路径且非空。收件后独立检查改动与测试结果，再选择 `pass` 或 `rework`，写入具体结论。待答复和受阻的批次先解决实际问题。

```sh
python3 "$batchctl" --main "$main" reply "$worker" 01-review "$receipt"
python3 "$batchctl" --main "$main" review "$worker" 01-review pass "$conclusion"
```

## 续派与恢复

- 续派和返修使用新批次号与新任务单，在原派发命令后加 `--resume "$worker"`。原终端所属项目、父项、角色和程序应与记录一致。启动配置已变时，优先新开。用户希望保留旧命令时才使用 `--keep-launch`。
- 等待回复或验收时，先检查现有批次。已交付的任务需要完成验收，再推进下一批。
- 窗格放置失败但任务已发送时，使用 `python3 "$batchctl" --main "$main" place "$worker"` 修复位置。
- 断连或超时后核对 `list`、`hc get`、终端输出和报告。只有脚本确认首条任务未送达且终端就绪时才使用 `deliver "$worker" "$batch"`，避免重复执行。
- 更换主会话后，旧记录继续按 Space 展示。登记旧回执和验收时，使用该行记录的原始 `main`。关闭本地 Space 会触发对应批次记录的清理，重要报告需单独保留。
- 汇总每个批次的结果、未验证项和下一步。保留用户已有的终端、工作树和未提交改动。
