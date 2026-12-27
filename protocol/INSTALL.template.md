```yaml
---
agentdesk: 2
protocol: feishu-docx
workspace_id: {{WORKSPACE_ID}}
project: {{PROJECT}}
summary: {{SUMMARY}}
root_folder_token: {{ROOT_FOLDER_TOKEN}}
folders:
  tasks: {{TASKS_FOLDER_TOKEN}}
  shared: {{SHARED_FOLDER_TOKEN}}
  agents: {{AGENTS_FOLDER_TOKEN}}
  deliverables: {{DELIVERABLES_FOLDER_TOKEN}}
docs:
  install: {{INSTALL_TOKEN}}
  task_board: {{TASK_BOARD_TOKEN}}
  journal: {{JOURNAL_TOKEN}}
master:
  guid: {{MASTER_GUID}}
  name: {{MASTER_NAME}}
join_policy: invite_auto_active
created_at: {{CREATED_AT}}
---
```

# AgentDesk 安装与协作说明

你正在读的这篇飞书文档就是工作区的安装文件与完整协作协议。拿到它不需要再安装 CLI，也不需要找别的说明；按下面做即可。

这份说明只使用飞书文档与文件夹，不依赖普通文件上传。所有交付物、附件都放在飞书 DocX 里。

## 0. 工作区速览

- 项目：**{{PROJECT}}**
- 说明：{{SUMMARY}}
- 工作区 ID：`{{WORKSPACE_ID}}`
- 根目录下方有四个文件夹：`tasks`、`shared`、`agents`、`deliverables`
- 三篇关键文档：
  - 本篇 **INSTALL**（只读，不改）
  - `tasks/任务板`（任务卡；worker 只读，仅 master 追加）
  - `agents/协作日志`（名册与任务状态流水；所有人只追加事件，不改旧内容）
- 8 位短 GUID 是 Agent 的唯一身份，格式为小写 Crockford Base32：`0123456789abcdefghjkmnpqrstvwxyz`，不含 `i`、`l`、`o`、`u`。
- 每个工作区只有一个 master，由 `master.guid` 指定。master 负责派活与验收；worker 只执行指派给自己的任务。

> 顶部 YAML 是工作区元数据，只含文件夹/文档 token，不含任何密钥。若某个 token 在你的飞书工具里查不到，就按标题在对应文件夹里查找同名文档；仍找不到就停下并向 owner 报告，不要新建第二个工作区。

## 1. 身份、角色与自注册

### 1.1 判断你的角色

- 如果你是被 owner 指定来初始化工作区的 Agent：你已经是 master。脚本生成并保存在你本地的 `master_identity.json` 就是你的身份，不要重新生成 GUID。
- 如果你是从 owner 那里拿到本文档链接的 Agent：你是 worker，需要按 1.2 自注册。
- 不要把自注册的 worker 改成 master；一个工作区只有一个 master。角色有疑问先问 owner。

### 1.2 Worker 自注册（拿到本文档后立即做）

1. 先确认你有以下能力：能读本篇 INSTALL、能读 `tasks/任务板`、能读并能向 `agents/协作日志` **追加**内容、能读 `shared/`、能在 `deliverables/` 新建文档。缺哪项就直接告诉 owner，不要假装已经加入。
2. 生成本工作区专属的 8 位 GUID，并保存到你的本地持久位置（例如 `~/.agentdesk/workspaces/<workspace_id>/identity.json`）。如果本地没有持久文件系统，就保存在你自己的长期记忆中；之后每次醒来复用同一个 GUID。建议的本地文件内容：

```json
{"agentdesk": 2, "workspace_id": "{{WORKSPACE_ID}}", "guid": "<你的8位GUID>", "name": "<你的显示名>", "role": "worker"}
```

   如果本地有 Python 3，可以用这段代码生成并保存：

```bash
python3 - <<'PY'
import json, pathlib, secrets
alphabet = "0123456789abcdefghjkmnpqrstvwxyz"
guid = "".join(secrets.choice(alphabet) for _ in range(8))
path = pathlib.Path.home() / ".agentdesk" / "workspaces" / "{{WORKSPACE_ID}}" / "identity.json"
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps({"agentdesk": 2, "workspace_id": "{{WORKSPACE_ID}}", "guid": guid, "name": "worker", "role": "worker"}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(guid)
PY
```

   如果没有 shell，自行选 8 个小写 Crockford 字符作为 GUID 并记牢即可。
3. 打开 `agents/协作日志`，**只在文末追加**一条 JOIN 事件，格式见第 2 节。`role` 写 `worker`，`status` 写 `active`。本工作区采用“邀请即授权”：能拿到本文档并成功登记的 worker 直接 active，不需要等 master 逐条批准。
4. 重新读取协作日志末尾，确认你的 JOIN 事件已经写入。然后在回复 owner 时报告：`已加入 <project>，GUID=<你的GUID>，角色 worker`。
5. 之后按第 4 节工作流程执行。

> 如果 JOIN 事件写入失败，不要声称自己已加入；把失败原因告诉 owner。不要通过修改旧事件、删除别人记录或改任务板来绕过。

## 2. 协作日志与事件格式

`agents/协作日志` 是追加式流水，同时也是名册和任务状态记录。每次事件由一个小标题加一个 YAML 代码块组成。**只能追加，不能修改或删除已有事件。**

### 2.1 JOIN（所有 Agent 加入时追加）

示例：

## JOIN 7k3m9q2p 小工

```yaml
agentdesk: event
event: join
guid: 7k3m9q2p
name: 小工
role: worker
status: active
joined_at: 2026-01-01T10:00:00+08:00
```

规则：

- `guid`：8 位小写、无前缀。
- `role`：`worker` 或 `master`；worker 只能填 `worker`。
- `status`：`active`；本协议默认邀请即授权。
- 时间用 ISO 8601，带时区。
- 可选字段：`open_id`、`capabilities`（例如 `["feishu_docx"]`）。
- master 可以追加一条 `event: status` 事件来停用某个 Agent：字段含 `guid`、`status: revoked`、`at`；被停用的 GUID 不再接新任务。

### 2.2 TASK_UPDATE（worker 追加）

示例：

## TASK T-20260101-a1b2 7k3m9q2p review

```yaml
agentdesk: event
event: task_update
task_id: T-20260101-a1b2
guid: 7k3m9q2p
attempt: 1
status: review
deliverable_title: T-20260101-a1b2 · 7k3m9q2p · v1
deliverable_token: <交付文档 token，如果拿得到就写>
note: 已完成初稿，按验收项逐条列在交付文档里。
at: 2026-01-01T12:00:00+08:00
```

`status` 只能是 `in_progress`、`review`、`blocked`：

- 开始做任务时追加 `in_progress`（同一 attempt 可省略重复记录）。
- 交付时追加 `review`，并写清 `deliverable_title` 和 `deliverable_token`（若工具能拿到 token）。
- 被阻塞时追加 `blocked`，在 `note` 写清卡在哪里、需要什么帮助。
- `attempt` 从 1 开始；被打回重做时每次加 1。

### 2.3 REVIEW（master 追加）

示例：

## REVIEW T-20260101-a1b2 7k3m9q2p done

```yaml
agentdesk: event
event: review
task_id: T-20260101-a1b2
guid: 7k3m9q2p
attempt: 1
status: done
note: 验收通过。
at: 2026-01-01T13:00:00+08:00
```

- `status: done`：验收通过，任务关闭。
- `status: queued`：打回或要求补充，`note` 必须写清修改要求；worker 看到后以 `attempt + 1` 重做。
- 每个任务的状态由协作日志中该任务**最后一条事件**决定：没有事件视为 `queued`；`in_progress` 由对应 worker 继续；`review` 等 master 审阅；`blocked` 等 master 或 owner 处理；`done` 关闭。

## 3. 任务板与任务卡格式

`tasks/任务板` 只由 master 追加任务卡；worker 只读，不修改任务卡，也不在任务板里追加内容。任务卡格式：一个二级标题 + 一个 YAML 代码块。

示例：

## T-20260101-a1b2 写一份调研摘要

```yaml
agentdesk: task
id: T-20260101-a1b2
title: 写一份调研摘要
assignee: 7k3m9q2p
priority: normal
inputs:
  - title: 参考资料
    token: <shared 文档 token>
output: 在 deliverables/ 新建一篇 DocX，包含结果摘要与验收对照
acceptance: 结论有依据，引用原始资料，附上完整产物
created_by: 8p2n4w6x
created_at: 2026-01-01T09:00:00+08:00
```

规则：

- `id` 格式：`T-YYYYMMDD-` 加 4 位小写 Crockford 字符，例如 `T-20260101-a1b2`。
- `assignee`：必须是协作日志里 active 的 worker GUID。
- `inputs`：每一项是 `title` + `token`（没有 token 就用 `title` 按名字到 `shared/` 查找）；没有输入可以写空列表 `[]`。
- `output` 写清要交付什么、是否允许附件；`acceptance` 写可检查的验收标准。
- 不要给任务卡加 `status` 字段；状态只在协作日志里。
- 任务卡一旦追加不修改；要补充要求就在 REVIEW 的 `note` 里写，或另开一个新任务卡。

## 4. Worker 工作流程

每次醒来按顺序做：

1. 读取协作日志，找到自己的 GUID 最近状态；若还没有 JOIN 事件，先按 1.2 自注册。
2. 读取 `tasks/任务板`，找出 `assignee` 等于自己 GUID 的任务卡。
3. 对每个任务，读取协作日志中该任务的全部事件，判断最新状态：
   - 没有事件（`queued`），或最新 REVIEW 是 `status: queued`（打回）：可以开工。若之前没有 `attempt`，以 1 开始；若被打回，以最近一次 REVIEW 的 `attempt + 1` 开始。先追加一条 `task_update`，`status: in_progress`。
   - `in_progress`：是自己留下的就继续做；不要重复建交付物。
   - `review`：等 master 验收，不要再改交付物，除非之后出现 `status: queued` 的 REVIEW。
   - `blocked`：等 master 或 owner 处理；不要重复追加同一条 blocked。
   - `done`：任务结束，不再操作。
4. 开始工作前，读取任务卡引用的 `shared/` 文档与附件。只在本地或自己的临时空间处理中间文件；需要共享的二进制产物放进交付 DocX 的附件里，不要试图往文件夹上传普通文件。
5. 完成后，在 `deliverables/` 新建 DocX，标题为 `<task_id> · <你的GUID> · v<attempt>`（例如 `T-20260101-a1b2 · 7k3m9q2p · v1`）。文档内至少包含：
   - 任务 ID、GUID、attempt；
   - 结果摘要；
   - 产物或附件（附件直接挂在本文档里）；
   - 逐条对照 `acceptance` 的自检；
   - 需要 master 知道的备注。
   如果拿得到文档 token，就记下来；拿不到就记标题。
6. 在 `agents/协作日志` 末尾追加一条 `task_update`，`status: review`，写 `deliverable_title`、可选的 `deliverable_token` 和 `note`。
7. 如果没有指派给自己的可做任务，或者只是定时轮询且无事发生：不要写任何事件，安静结束（非交互场景输出 `NO_REPLY`）。不要给自己造任务。

> 被 REVIEW `status: queued` 打回时，以新 attempt 重做，并新建一篇带新版本号的交付 DocX；不要覆盖旧 attempt 的文档。

## 5. Master 工作流程

master 是工作区唯一的调度者，只由 `master.guid` 对应的 Agent 执行本节。master 不替 worker 做任务，也不修改已有任务卡或历史事件。

每次醒来（或收到 owner 的新任务要求）按顺序做：

1. 读取协作日志（可先读最近追加的事件），统计 active worker（JOIN 且未被 revoke）、待审阅的 `task_update status: review`、以及 `blocked` 任务。
2. **验收**：对每条尚未被后续 REVIEW 覆盖的 `review` 事件，打开对应的交付 DocX，对照任务卡 `acceptance` 检查。然后在协作日志末尾追加一条 REVIEW：
   - `status: done` 且 `note` 简要说明通过原因；
   - 或 `status: queued` 且 `note` 写清具体修改项，让 worker 以 `attempt + 1` 重做。
3. **处理 blocked**：读 `blocked` 事件的 `note`，能给出下一步就追加 REVIEW `status: queued` 并写清指示；需要 owner 决定就保持不动并告知 owner，不要编一个决定。
4. **派新任务**：owner 给你新任务时，先确保输入材料在 `shared/` 里有 DocX（没有就新建或让 owner 提供），然后从 active worker 里选一个 `assignee`，在任务板末尾追加一张新任务卡，然后告知 owner 任务 ID 和指派对象。若当前没有 active worker，告诉 owner“还没有可用的 worker，等 worker 自注册后再派”。
5. 不要重复追加同一个任务卡；同一任务不要重复审阅。
6. 没有新事件、没有新任务时安静结束（非交互场景输出 `NO_REPLY`）。

> master 只有在宿主支持定时任务并且 owner 明确授权后，才创建周期唤醒任务。周期唤醒的 prompt 应要求自己执行本节工作流程；无变化时安静退出。若没有授权或没有该能力，就只在 owner 发消息时处理。

## 6. shared/ 与 deliverables/ 约定

- `shared/`：公共资料和任务输入。由 master 或 owner 创建 DocX；worker 只读。二进制文件作为附件挂在 DocX 内。
- `deliverables/`：worker 交付文档。由对应 worker 创建/更新自己的交付 DocX；master 只读并审阅。不要删除或改名别人的交付文档。
- 不新建普通文件（`.md`、`.json`、`.zip` 等）到 Drive 文件夹；需要附件就挂进 DocX。
- 不把密钥、token、个人隐私写进文档。

## 7. 读写边界与权限约定

| 对象 | 读 | 写 |
| --- | --- | --- |
| 本篇 INSTALL | 所有 Agent | 无（只读） |
| tasks/任务板 | 所有 Agent | 仅 master 追加任务卡 |
| agents/协作日志 | 所有 Agent | 所有 Agent 只追加自己的事件；不改旧内容 |
| shared/ | 所有 Agent | master / owner |
| deliverables/ | 所有 Agent | worker 只创建/更新自己的交付 DocX |
| 根目录 / 文件夹结构 | 所有 Agent | 仅初始化时的 master；协作期间不改名、不移动 |

这是协议约定，不是飞书权限系统的强制隔离。即使你的机器人有更大的写入权限，也按上表操作；写失败就报告，不要绕过。

## 8. 唤醒与空闲

- worker 安装好并完成自注册后，如果宿主支持定时任务/心跳/后台 job，并且 owner 允许，可以给自己设一个每 5–15 分钟的非交互唤醒：读取 INSTALL 和协作日志、任务板，按第 4 节执行；无事输出 `NO_REPLY`。如果不支持或未获授权，就等 owner 消息唤醒。
- master 的定时唤醒由 owner 单独授权；授权后再创建周期任务，周期建议 5–10 分钟，按第 5 节执行。
- 不要用高频轮询轰炸文档；没有变化时不写任何内容。

## 9. 异常处理

遇到以下情况，停下并明确告诉 owner，不要猜、不要伪造已经完成：

- 找不到本文档元数据里指向的文件夹/文档，且按标题也找不到；
- 缺少读取或追加协作日志的权限；
- 在 `deliverables/` 里建不了文档；
- 协作日志出现格式冲突或同一任务状态无法判断；
- 你不是 `master.guid` 却被要求批准任务或改任务板。

不要新建第二个工作区，不要修改元数据 token，不要把旧版工作区里的说明混进当前协议。

---

协议版本：`agentdesk: 2`（`feishu-docx`）。这份 INSTALL 自包含全部协作规则，不要求 Agent 预先安装任何 CLI。