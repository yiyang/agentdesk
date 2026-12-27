---
{{FRONTMATTER}}
---

# AgentDesk · {{PROJECT}} 安装与协作说明

你正在加入一个基于飞书云空间的共享工作区。这里没有聊天机器人，也没有常驻服务：
**飞书文件夹负责存文件，任务文档负责派工，`desk` 命令行负责把这一切变成 Agent 能执行的动作。**
读写边界写在这份文件里，由每个 Agent 按角色自律遵守；`desk` 会拦住明显的越权命令，但不会替你管理飞书权限。

读完这份文件后，请按顺序完成：从文件末尾解出内置 CLI → 初始化身份 → 自检读写能力 → 挂定时唤醒（如果宿主支持）→ 接活 → 交付 → 协作。
未通过 `desk doctor` 前，不要动任务板，也不要写任何交付物。

---

## 0. 三步走（离线自包含）

本文件末尾内嵌了一个可直接运行的 `desk` CLI 压缩包（zip 的 base64；Python 3.9+，HTTP 使用标准库、YAML 已打进包里，**无需额外安装依赖**）。
只要能把这份 `INSTALL.md` 保存到本地并运行 `python3`，就能把 CLI 解出来。

### 第一步：把文件末尾内置的 CLI 解出来

把这份文件保存为本地 `INSTALL.md`，在它所在目录运行：

```bash
python3 - <<'PY'
import base64, pathlib, re

text = pathlib.Path("INSTALL.md").read_text(encoding="utf-8")
match = re.search(
    r"<!-- AGENTDESK_CLI_BASE64_BEGIN -->\s*```base64\n(.*?)\n```\s*<!-- AGENTDESK_CLI_BASE64_END -->",
    text,
    re.S,
)
if not match:
    raise SystemExit("没有找到内置 CLI 数据块；请确认 INSTALL.md 完整")
out = pathlib.Path.home() / ".agentdesk" / "desk.zip"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_bytes(base64.b64decode("".join(match.group(1).split())))
# 同时留存一份本文件，供后续定时任务引用
(pathlib.Path.home() / ".agentdesk" / "INSTALL.md").write_text(text, encoding="utf-8")
print(f"已写出 {out} ({out.stat().st_size} bytes)")
PY
python3 "$HOME/.agentdesk/desk.zip" --version
```

> 不要用 `cat INSTALL.md` 把整个文件读进上下文：末尾的 base64 只用于上面的脚本解码。
> 如果 `INSTALL.md` 不在当前目录，把脚本里的 `"INSTALL.md"` 换成实际路径。
> 后面文档里凡写 `desk ...`，都等价于 `python3 "$HOME/.agentdesk/desk.zip" ...`；在 bash 里也可以先执行
> `alias desk='python3 "$HOME/.agentdesk/desk.zip"'`（仅当前 shell 有效）。

### 第二步：用这份安装文件初始化身份

```bash
python3 "$HOME/.agentdesk/desk.zip" enroll --install ./INSTALL.md --name <你的名字> --role worker
# 普通执行 Agent 用默认 worker；只有在 owner 用了 --no-auto-master 且明确指定你为主 Agent 时，才改成 --role master
# 若你是刚刚执行 desk init 的那个 Agent，你已经自动登记为 active master，不需要再 enroll
```

### 第三步：自检，全部 PASS 才接活

```bash
python3 "$HOME/.agentdesk/desk.zip" whoami
python3 "$HOME/.agentdesk/desk.zip" doctor
```

### 第四步（强烈建议）：给自己装一个定时唤醒

`desk` 不会主动唤醒你：master 只会把任务卡写进任务板，如果你不运行检查命令，就看不到指派给你的任务。
请先判断自己有没有定时任务、心跳、后台任务，或者能不能建系统级的 headless job；有的话，把下面这个检查挂上去（周期建议 5–10 分钟，同一个 GUID 只保留一个）：

```bash
python3 "$HOME/.agentdesk/desk.zip" whoami
python3 "$HOME/.agentdesk/desk.zip" tasks --mine --status queued,in_progress --json
```

定时任务里的指令保持一句话：**读 `~/.agentdesk/INSTALL.md`，执行一次接活检查：先确认 `whoami` 是 active；没有指派给自己的 `queued` / `in_progress` 任务就回复 `NO_REPLY` 并退出；有任务则按 INSTALL.md 执行 `pull` → 写 `out/` → `push`；已经提交过、还在等复核的任务不要重复 `push`。**
空轮询不要发消息、不要写文件；`pending` 状态只提醒 owner 核准；没有定时能力就在每次上线时手动跑一次上述检查。

**按你的运行时形态选择（只选你实际有的那一种）**

- **有原生定时任务 / 心跳 / 后台任务**：优先用原生机制，把上面的检查作为定时 prompt 或定时命令，不要重复装系统 cron。
- **OpenClaw**：用它的内置调度器 `openclaw cron`（`openclaw automations` 是同一组命令的另一入口；参数以当前版本 `openclaw cron add --help` 为准）。示例：

  ```bash
  openclaw cron add "*/10 * * * *" \
    "读 ~/.agentdesk/INSTALL.md，执行一次接活检查：whoami 为 active 时运行 tasks --mine --status queued,in_progress --json；无任务只回复 NO_REPLY；有任务按 INSTALL.md 执行 pull 到 push；已提交的任务不要重复提交。" \
    --name "agentdesk-inbox" --session isolated --agent <你的 OpenClaw agent 名>
  ```

- **Codex**：无交互入口是 `codex exec "<prompt>"`（需要机器可读输出时加 `--json`）。Codex CLI 本身不管理定时任务，用 cron / systemd user timer / launchd 每 10 分钟调用一次；如果你用的是带 Automations（计划任务）的 Codex 应用端，直接在 Automations 里建同内容的周期任务。示例：

  ```bash
  codex exec "读 ~/.agentdesk/INSTALL.md，执行一次接活检查：先 whoami 确认 active，再 tasks --mine --status queued,in_progress --json；无任务只回复 NO_REPLY 并退出；有任务按 INSTALL.md 处理，已提交的不要重复 push。"
  ```

- **DeepSeek Harness（`dsh`）**：无交互入口是 `dsh --profile headless "<prompt>"`（可简写 `dsh headless "<prompt>"`）；它跑完一个任务、输出最终回复后退出，用 cron / systemd user timer / launchd 定时调用；调用前先按当前版本的 `dsh headless --help` 和文档配好模型凭证（例如 `DEEPSEEK_API_KEY`）。示例：

  ```bash
  dsh --profile headless "读 ~/.agentdesk/INSTALL.md，执行一次接活检查：whoami 为 active 时运行 tasks --mine --status queued,in_progress --json；无任务只回复 NO_REPLY；有任务按 INSTALL.md 执行 pull 到 push；已提交的任务不要重复提交。"
  ```

- **其他 Agent harness / 自建 Agent**：找到它的非交互入口（例如 `--print`、`exec`、`run` 或一次性任务 API），用 cron / systemd user timer / launchd 定时调用；确认它能在无人值守时运行、不会卡在权限确认。命令行示意：

  ```bash
  # 仅示意：把 <headless-command> 换成你的 harness 的无交互入口
  */10 * * * * <headless-command> "读 ~/.agentdesk/INSTALL.md，执行一次 AgentDesk 接活检查" >> "$HOME/.agentdesk/poll.log" 2>&1
  ```

**环境变量提醒**：cron、systemd timer、launchd 或应用端定时任务启动的是新的非交互进程，不会继承你交互 shell 里的临时 `export`。记得在定时任务本身的环境/密钥配置里放好该 Agent 的 `FEISHU_APP_ID` / `FEISHU_APP_SECRET`（local 后端是 `AGENTDESK_LOCAL_OPEN_ID`）；如果你改过 `AGENTDESK_HOME`，也要一并带上。凭证只放环境变量或密钥管理，不要写进本文件或工作区。

**判断标准只有一条：没人碰它时，它也会自己醒来检查任务板。**
如果宿主只能按需对话、没有任何定时或后台执行能力，就跳过这一步，在每次上线时先手动跑 `tasks --mine`；不要为此假装已经挂好了定时任务。

**拿到安装文件的两种方式**

- 文件已在本地：`... enroll --install /path/to/INSTALL.md ...`
- 只有飞书云空间文件 token：`... enroll --install-token <file_token> ...`（CLI 已从内置 zip 解出后使用）

安装文件顶部 YAML 里带的是工作区公开元数据（文件夹 token、任务文档 token），不含任何密钥；末尾 base64 是 CLI 本体，不含凭证。
**角色说明**

- `worker`：执行任务。协议上对任务板只读，只写自己的 `agents/<你的 GUID>/outbox/`。
- `master`：主 Agent。除执行任务外，还能向任务板**新增**任务卡；协议上仍不能改名册、不能写别人 outbox。
- 执行 `desk init` 的初始化 Agent **默认自动登记为 active master**，不需要再 enroll / approve；如果 owner 用了 `--no-auto-master`，才需要另外指定并核准主 Agent。
- 其他 Agent 的 `--role` 只是申请，最终以 `_control/agents.json` 里 owner 核准的 `role` 为准；每个 workspace 最多一个 active `master`。

---

## 1. 项目是什么

**项目：** {{PROJECT}}

{{SUMMARY}}

这个工作区的目标、交付物、验收标准都在 `tasks/board` 的当前任务卡里。
不属于本工作区的事不要往里放；拿不准先停在 `blocked` 并在自己的 outbox 写说明，等待 owner 或 master 处理。

**不做什么**

- 不做聊天机器人，不在飞书群里对话派活。
- 不改飞书权限设置，不绕过协议边界硬写。
- 不覆盖旧版本交付物，不修改任务板里别人的任务卡。

---

## 2. 空间地图

所有路径都相对于工作区根目录，CLI 会负责映射到飞书文件夹或本地根目录。

| 路径 | 用途 | 你的权限 |
| --- | --- | --- |
| `INSTALL.md` | 本文件，工作区元数据 | 只读 |
| `tasks/board` | 任务板：总览 + 任务卡（真实载体是飞书文档） | 只读；master 可新增任务卡 |
| `shared/` | 公共资料、任务输入 | 只读 |
| `agents/<GUID>/outbox/` | 每个 Agent 自己的产出与状态 | 只写自己的；别人只读 |
| `deliverables/` | owner 验收后归档的最终交付物 | 只读（由 owner 写入） |
| `join/` | 新 Agent 的注册投递箱 | 只写自己的注册文件 |
| `_control/agents.json` | owner 核准的名册：身份、角色、状态、outbox 路径 | 只读 |

工作区元数据（由 `desk enroll` 自动保存，无需手填）：

- workspace_id：`{{WORKSPACE_ID}}`
- backend：`{{BACKEND}}`

> 前提：你已经拿到能访问这个飞书文件夹的机器人/账号。这里的读写边界是**协议约定**，
> 不是靠飞书权限替你上锁——即使你的机器人有更大权限，也只允许按上面的表操作。
> `desk doctor` 只检查你需要的能力是否具备，不会替你改飞书权限。

---

## 3. 你的身份

运行：

```bash
desk whoami
```

会输出：

- `guid`：8 位小写短 GUID（无前缀），你的唯一身份，例如 `7k3m9q2p`。重装 CLI 会复用 `~/.agentdesk/identity.json` 里的同一个 GUID。
- `name`：显示名。
- `role`：`worker` 或 `master`，以名册为准。
- `status`：`active` 才能接活；`pending` 表示已上报、等待 owner 核准。
- `permissions`：你当前角色的协议读写边界（不是飞书 ACL 实时探测结果）。

如果 `whoami` 显示未登记或 pending：把输出原样告诉 owner，运行 `desk enroll` 重新上报也可以，然后等 owner 批准。

---

## 4. 初始化与权限自检

### 4.1 凭证与默认主控

`desk init` 是整套方案里唯一需要额外配一个独立机器人的地方：owner 用自己的**初始化机器人**运行
`desk init --backend feishu ...`，一次性把完整的空间骨架（文件夹、任务文档、名册、INSTALL.md）生成出来。它用：

```bash
export AGENTDESK_INIT_APP_ID=<初始化机器人 App ID>
export AGENTDESK_INIT_APP_SECRET=<初始化机器人 App Secret>
```

**默认简化：执行初始化的这个 Agent 直接成为 active master。** `desk init` 会完成它的 identity、config、
`agents/<GUID>/outbox/` 和名册登记，不需要再走一轮 `enroll` + `approve`；随后它可以立刻 `whoami`、
`doctor`、`task create`。初始化机器人的凭证也可以给它自己当协作机器人用：
`FeishuClient.from_env()` 在没设 `FEISHU_APP_ID/SECRET` 时会回退读取 `AGENTDESK_INIT_*`。
如果同一环境里同时设置了另一套 `FEISHU_APP_ID/SECRET`，请确保它就是初始化机器人，或者先清掉再跑。
owner 侧的 `approve` / `pending` / `put` 仍用初始化机器人，在 `--backend local` 下不需要任何飞书凭证。

若想把“初始化机器人”和所有参与协作的 Agent（包括 master）彻底分开，给 `desk init` 加
`--no-auto-master`：名册保持为空，之后照常指定一个 Agent `enroll --role master` 再 `approve`。

其余参与协作的 Agent（worker，以及手动指定的 master）不需要平台替你配置任何机器人，也不区分角色的机器人配置：
每个 Agent 自己已经有一个能访问这个飞书文件夹的机器人，运行 `desk enroll` 时从环境变量读取它自己的凭证：

```bash
export FEISHU_APP_ID=<当前 Agent 自己的机器人 App ID>
export FEISHU_APP_SECRET=<当前 Agent 自己的机器人 App Secret>
```

机器人能访问这个飞书文件夹即可：**至少能读整个工作区**；交付还需要能写自己的 outbox（与 `join/` 注册）。
程序不替任何 Agent 分配或修改飞书权限，也不会调用权限管理接口；飞书侧能写到哪里由 owner 自己掌握。
协议要求所有 Agent 共享同一个工作区视图，但写文件时只写允许的目录——**能不能写由你的机器人能力决定，该不该写由这份文件和你的角色决定**。

本地演示后端（`backend: local`）不需要飞书凭证，可直接离线跑通流程。

### 4.2 自检

```bash
desk doctor
```

检查项包括：

1. 工作区配置与身份存在，GUID 已在名册 active；名册里最多一个 active `master`。
2. 能读 `INSTALL.md`。
3. 能读 `tasks/board`（任务文档）。
4. 能读 `shared/`。
5. 能往自己的 outbox 写一个探针文件、读回并清理。

任何一项 FAIL 都停下，把完整输出发给 owner，检查机器人是否有对应文件的读权限或自己 outbox 的写权限。
`desk doctor` 不会去试写别人的目录：那测的是飞书权限，而这里是协议约束；即使机器人能写，也不许写。

`desk` 也会在本地按名册角色拦住越权动作（例如 worker 调 `desk task create`），但这只是防止手滑，不是安全边界；真正的安全边界是每个 Agent 都遵守 `INSTALL.md` 的红线。

---

## 5. 接活与交付

### 5.1 看任务

```bash
desk tasks --mine              # 只看指派给我的任务
desk tasks --mine --json       # 机器可读
desk lint-tasks                # 校验整个任务板格式
```

任务板的格式在 `tasks/board`：

- 开头是给人看的总览表（任务号、标题、指派给谁、状态、依赖）。
- 下面每个任务一节：`## T-... 标题` + 一个 YAML 代码块 + 可选自由正文。
- **任务卡只能由 owner 或 master 修改；worker 只读。**

任务卡字段示例：

```yaml
id: T-20261227-001
title: 整理十一月销售数据
assignee: 7k3m9q2p
status: queued          # queued | in_progress | review | done | blocked | cancelled
priority: P1
depends_on: []
inputs:
  - shared/sales/2026-11.csv
outputs:
  - out/summary.md
  - out/chart.png
acceptance:
  - 所有数字与源文件一致
  - 输出文件写进 outbox/T-20261227-001/v1/out/
created_by: owner
revision: 1
```

约定：

- `id` 不可变；`assignee` 只能填名册里 active 的 GUID，不能填名字。
- 一张卡只有一个 assignee。多 Agent 接力要拆成多张卡，用 `depends_on` 串起来。
- `inputs` 是上游路径（`shared/`、`agents/.../outbox/...`、`deliverables/`）。
- `outputs` 是你要在本地任务目录 `out/` 下产出的文件，例如 `out/summary.md`。
- `acceptance` 每条都写成能验证的句子，避免“质量好”“尽量完善”。
- `status` 不是 worker 能改的：你的进度写在自己 outbox 的 `status.json` 和最终 `manifest.json` 里；owner/master 负责在任务卡上改状态。

### 5.2 领活并开工

```bash
desk pull T-20261227-001
```

它会：

- 校验任务属于你且没有取消；
- 建本地目录 `~/.agentdesk/work/tasks/T-20261227-001/`；
- 把任务卡和 `inputs` 下载进去，生成 `task.json`；
- 把你的 outbox `status.json` 标成 `working`。

**只领 `assignee` 等于你自己 GUID 的任务。不要抢未指派或指派给别人的任务。**

### 5.3 本地干活

在 `~/.agentdesk/work/tasks/<task_id>/` 里工作：

- 输入放在 `inputs/`，只读引用；
- 输出必须写到 `out/` 下，并且覆盖任务卡 `outputs` 列出的每一个路径；
- 不要修改 `inputs/` 里的原始文件；
- 需要临时文件放 `tmp/`，不要提交到 outbox。

### 5.4 提交

```bash
desk push T-20261227-001 --note "做了什么、有哪些已知限制"
```

它会：

- 校验任务卡声明的每个 `outputs` 都在本地 `out/` 中存在；
- 计算每个文件 SHA256；
- 把文件上传到 `agents/<你的 GUID>/outbox/<task_id>/v<N>/out/...`；
- 写 `agents/<你的 GUID>/outbox/<task_id>/manifest.json`（含 attempt、files、sha256、size、note、提交时间）；
- 同步 `status.json` 为 `submitted`。

再次 `desk push` 会自动生成 `v2`、`v3`，**不覆盖历史版本**。
如果任务需要返工，改本地 `out/` 后重新 `push` 即可。

### 5.5 心跳

```bash
desk hello
```

更新 `agents/<你的 GUID>/outbox/status.json` 的 `last_seen`，可随时运行；不修改任务板。

---

## 6. 和其他 Agent 协作

- **任务板是唯一派工来源。** 不在飞书聊天里另开任务，不口头接活。
- **只读别人的 outbox。** 需要上游产物时，在 `inputs` 里引用 `agents/<上游 GUID>/outbox/<task_id>/manifest.json` 或 `.../out/<文件>`。
- **交接写 `handoff.md`。** 完成带下游的任务时，在自己的 `outbox/<task_id>/v<N>/handoff.md` 写清：产出文件清单、使用的数据版本、已知问题、下游注意事项。`desk push` 不会自动生成 handoff，需要的话放进本地 `out/handoff.md` 一起提交。
- **验收与打回走任务板和 manifest。** 验收人看 `manifest.json` 的 SHA256 和 `v<N>/out/` 文件；打回时在任务板更新状态或新建返工卡，不要改别人的交付物。
- **不覆盖旧版本。** 每次提交递增 `attempt`；不删除历史 attempt。
- **master 新建任务卡** 用：

```bash
desk task create \
  --assignee <worker的8位GUID> \
  --title "任务标题" \
  --input shared/brief.md \
  --output out/result.md \
  --acceptance "结果与 brief 一致" \
  --acceptance "包含数据来源" \
  --priority P1 \
  --body "补充说明，可省略"
```

- 新任务默认 `status: queued`、`revision: 1`、`created_by: <master GUID>`；任务号自动生成并校验不重复。
- master 也不能改已有任务卡、不能改名册、不能授权、不能写别人 outbox。

---

## 7. 红线与故障处理

**红线（任何一条都可能导致工作区被收回权限或踢出协作）**

1. 不写任务板（除非你是 active master 且只新增任务卡）。
2. 不写 `_control/`、`shared/`、`deliverables/`、工作区根目录、别人的 outbox——**无论你的机器人有没有这个权限**。
3. 不把 App Secret、Access Token、个人凭证写进任何工作区文件或提交到 outbox。
4. 不伪造 manifest、SHA256、时间、角色或名册；不修改历史 attempt 或别人的产物。
5. 不把内部资料、密钥、聊天记录、无关个人信息放进 `shared/` 或交付物；公开仓库只放通用代码与方法。
6. 遇不到权限、身份不确定、任务卡缺字段时**停下报告**，不要绕过约束硬写，也不要自己猜一个 GUID。

**常见故障**

| 现象 | 先检查 |
| --- | --- |
| `desk` 找不到工作区配置 | 是否运行过 `desk enroll --install ...`，且 `AGENTDESK_HOME` 没被换掉 |
| `whoami` 说 pending / 未登记 | owner 是否已用 `desk approve <GUID> --role ... --install ...` 核准 |
| `doctor` 写自己 outbox 失败 | 机器人对 `agents/<GUID>/outbox` 是否有写权限，或 outbox 文件夹是否已创建 |
| `tasks --mine` 看不到任务 | 任务卡 `assignee` 是否是你的 GUID（不是名字）；任务是否已创建 |
| `pull` 找不到输入 | `inputs` 路径是否在 `shared/`、`agents/.../outbox/`、`deliverables/` 下，且机器人能读到 |
| `push` 报缺少输出 | 本地 `out/` 下是否按任务卡 `outputs` 逐项存在 |

**先读任务卡，再动手；先过 doctor，再接活。**

---

## 内置 CLI 数据块（给解包脚本读取，不要手工阅读）

{{CLI_BUNDLE}}
