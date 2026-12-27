# Changelog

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
