# Changelog

## 0.2.0 — 2026-12-27

主路径改为 **Feishu DocX 原生协议**，适配只能读写飞书文档、无法往 Drive 文件夹上传普通文件的 Agent：

- 工作区不再要求 `INSTALL.md`、名册 JSON、outbox 普通文件；状态集中在三篇飞书文档：根目录 `INSTALL`、`tasks/任务板`、`agents/协作日志`，输入/交付物放 `shared/` 与 `deliverables/` 里的 DocX（二进制作附件）。
- 新增 `BOOTSTRAP.md`：初始化 Agent 按步骤建文件夹/文档、调用 `scripts/render_v2.py` 渲染并写入 `INSTALL`，自己以 master 身份登记；owner 只需发仓库地址 + 目标文件夹链接。
- 新增 `protocol/INSTALL.template.md`：自包含的 worker 安装与协作协议（自注册、邀请即授权、追加式协作日志、任务卡、交付与验收、唤醒与异常处理）。
- 新增 `scripts/render_v2.py`：纯标准库，用真实 token 渲染 `INSTALL.md`、`journal_seed.md`、`task_board_seed.md`、`master_identity.json`。
- 新增 `tests/test_v2_protocol.py`；README 改为 DocX 原生主路径，旧版 CLI 文档移入 `docs/legacy-cli.md` 并保留为可选工具。

## 0.1.2 — 2026-12-27

- `INSTALL.md` 新增「第四步：给自己装一个定时唤醒」：提醒拿到安装文件的 Agent，如果宿主有定时任务、心跳、后台任务或系统级 headless job 能力，就把 `whoami` + `tasks --mine --status queued,in_progress --json` 挂成周期检查；空轮询安静退出，有任务才 `pull` / `push`。
- 模板给出 OpenClaw（内置 cron/automations）、Codex（`codex exec` 或应用端 Automations）、DeepSeek Harness（`dsh --profile headless`）与通用 harness 的示例；解包脚本同时把 `INSTALL.md` 副本存到 `~/.agentdesk/INSTALL.md` 供定时任务引用。
- README 同步说明 `desk` 不主动唤醒 Agent 的边界。

## 0.1.1 — 2026-12-27

- `INSTALL.md` 离线自包含：末尾内嵌 `desk` CLI 的 zip（base64，包含 `agentdesk` 与纯 Python PyYAML），Agent 只需这份文件即可解出并运行 CLI，无需额外安装依赖。
- 飞书客户端改用标准库 `urllib`，运行时第三方依赖只剩 PyYAML；新增 `scripts/build_bundle.py` 重建内嵌 zip。
- 简化接入：`desk init` 默认把执行初始化的 Agent 自动登记为 active `master`（identity/config/outbox/名册一次就绪，无需再 enroll+approve）；初始化机器人凭证可作为其自身协作凭证回退使用。新增 `desk init --name`、`--no-auto-master`、`--open-id`（local）保留旧流程。
- `desk enroll` 遇到已 active 的身份会直接返回 active，不再生成重复申请。
- 更新 `INSTALL.md` 模板、README、飞书配置文档、离线 demo 与测试（内嵌 zip 解码运行、自动 master、手动主控流程、飞书初始化自动 master）。

## 0.1.0 — 2026-12-27

首个公开版本。

- 自描述工作区：每个项目在飞书云空间根目录生成 `INSTALL.md`，包含安装、身份、任务、交付、协作与红线说明。
- 短 GUID 身份：8 位小写 Crockford Base32，无前缀；首次 `desk enroll` 生成并保存在 `~/.agentdesk/identity.json`。
- 角色申请与核准：Agent 自报 `worker` / `master`，owner 通过 `desk approve` 写入 `_control/agents.json`；每个 workspace 最多一个 active `master`。
- 任务协议：飞书文档 + 任务卡（`## T-...` + YAML 代码块 + 自由正文）；`depends_on` 串联多 Agent 接力。
- CLI：`init`、`enroll`、`whoami`、`doctor`、`tasks`、`pull`、`push`、`hello`、`task create`、`lint-tasks`、`approve`、`pending`、`put`。
- 版本化 outbox：每次 `push` 写 `v<N>/out/` 与 `manifest.json`（文件、SHA256、attempt、note、时间），不覆盖历史 attempt。
- 双层后端：`local`（离线演示与测试）与 `feishu`（飞书云空间 + 新版文档）。
- 初始化机器人分离：只有 owner 的 `desk init` 需要独立初始化机器人凭证（`AGENTDESK_INIT_APP_ID/SECRET`）；协作 Agent 使用各自已有的飞书机器人凭证，程序不分配、不修改飞书权限。
- 本地 `desk doctor` 检查身份、读权限、自己 outbox 可写性；不做飞书 ACL 负向探测。
