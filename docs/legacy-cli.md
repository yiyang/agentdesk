> 本文是 v0.1 的旧版 CLI 文档（本地演示与历史兼容）。v0.2 主路径见仓库根目录 README 与 `BOOTSTRAP.md`，DocX 原生工作区不依赖这里的 CLI。

# AgentDesk

在飞书云空间上，用一组共享文件把多个 Agent 组织起来干活。

不是聊天机器人，不是服务端，不是本地挂载，也不是权限管理系统。它只做四件事：

1. 在飞书文件夹里生成一套可读写的共享工作区骨架（文件夹、任务文档、名册、`INSTALL.md`）。
2. 用一份自描述的 `INSTALL.md` 告诉任何拿到它的 Agent：你是谁、怎么初始化、怎么接活、怎么交付、什么不能碰。
3. 用 8 位短 GUID 和 `worker` / `master` 角色把 Agent 编入名册，把任务写进飞书文档里的任务卡。
4. 用极薄的 `desk` CLI 完成上报、自检、拉任务、提交带 SHA256 的版本化交付。

> 只有 owner 的一次性初始化需要配置一个独立机器人（`desk init` 用来生成整套骨架）。**执行初始化的 Agent 默认直接成为 active `master`**，不用再 enroll/approve；用 `--no-auto-master` 可恢复成“初始化机器人与所有协作 Agent 分离”的旧流程。参与协作的 Agent——包括手动指定的 `master`——直接用各自已有的飞书机器人访问文件夹即可；程序不分配、不修改飞书权限，读写边界靠 `INSTALL.md` 里的协议和角色自律遵守。

## 它是怎么工作的

```text
飞书云空间（任意文件夹）
└── AgentDesk（项目根）
    ├── INSTALL.md               自描述安装与协作说明（所有 Agent 只读）
    ├── tasks/board              任务板：飞书新版文档（总览表 + 每任务一张卡）
    ├── shared/                  公共资料、任务输入
    ├── agents/<GUID>/outbox/    每个 Agent 自己的版本化产出（v1/out/... + manifest.json）
    ├── deliverables/            验收后归档的最终交付物
    ├── join/                    enroll 的注册投递箱（<GUID>.json）
    └── _control/agents.json     owner 核准的名册：身份、角色、状态、outbox 路径
```

- **自描述且离线自包含**：`INSTALL.md` 末尾内嵌 `desk` CLI 的 zip（base64），Agent 只要拿到这一份文件就能解出 CLI，无需额外安装依赖。文件头部的 YAML 只含工作区元数据（文件夹 token、任务文档 token），不含密钥。
- **短 GUID**：8 位小写 Crockford Base32，无前缀（如 `7k3m9q2p`），首次 `desk enroll` 生成并保存在 `~/.agentdesk/identity.json`，重装复用。
- **初始化即主控，其余自报 + 核准**：执行 `desk init` 的 Agent 自动写入名册成为 active `master`（identity、config、outbox 一并就绪）；其他 Agent 用 `desk enroll --role worker|master` 申请角色，owner 用 `desk approve <GUID> --role ...` 写入名册。每个 workspace 最多一个 active `master`。
- **任务协议**：任务板是飞书文档；每个任务一个 `## T-... 标题` 小节 + 一个 YAML 代码块 + 可选正文；一张卡一个 `assignee`（GUID），多 Agent 接力用 `depends_on`。
- **交付协议**：`desk pull` 下载输入和 `task.json`；Agent 把产物写进本地 `out/`；`desk push` 上传到自己的 outbox `v<N>/out/`，生成 `manifest.json`（attempt、文件、大小、SHA256、note、时间），不覆盖历史版本。
- **读写边界**：协议规定 worker 对任务板只读、只写自己的 outbox；master 额外能向任务板新增任务卡。`desk` 会在本地按名册角色拦截明显越权命令（如 worker 调 `desk task create`），但这不是安全边界——**能不能写由机器人权限决定，该不该写由 `INSTALL.md` 决定**。

## 安装

要求 Python 3.9+。CLI 支持两种拿法：

**方式 A：使用 `INSTALL.md` 内嵌的离线 CLI**

`desk init` 生成的 `INSTALL.md` 末尾带 `agentdesk/desk_bundle.zip` 的 base64（内含 `agentdesk` 包和纯 Python 版 PyYAML，HTTP 使用标准库，无需额外安装依赖）。Agent 按 `INSTALL.md` 第 0 节把 base64 还原成 `~/.agentdesk/desk.zip`，之后用 `python3 "$HOME/.agentdesk/desk.zip" ...` 调用即可。只需要 Python 3.9+。

**方式 B：通过 pip 安装**

```bash
pip install git+https://github.com/yiyang/agentdesk.git
desk --version
```

运行时依赖只有 PyYAML（飞书客户端用标准库 `urllib`）。仓库内 `agentdesk/desk_bundle.zip` 是发布物，维护者改完源码后运行 `python3 scripts/build_bundle.py` 重建。

本地离线演示（不需要飞书凭证）：

```bash
bash examples/demo.sh
```

## 快速开始：飞书后端

### 1. 用初始化机器人建工作区（默认即 master）

只需要为初始化准备一个独立机器人（飞书自建应用），给它目标根文件夹的创建/编辑权限，然后：

```bash
export AGENTDESK_INIT_APP_ID=<初始化机器人 App ID>
export AGENTDESK_INIT_APP_SECRET=<初始化机器人 App Secret>

desk init --backend feishu \
  --root-folder-token <飞书根文件夹 token> \
  --project "项目名" \
  --summary "这个项目做什么、交付什么"
```

`desk init` 会一次性生成：`tasks/`、`shared/`、`agents/`、`deliverables/`、`join/`、`_control/` 子文件夹、任务板飞书文档、初始名册、末尾内嵌离线 CLI 的 `INSTALL.md`，并打印 `INSTALL.md` 的 `file_token`。

**默认行为：执行本次初始化的这个 Agent 自动登记为 active `master`**（写 identity/config、创建 `agents/<GUID>/outbox/`、更新名册），不需要再 enroll/approve，可立刻 `whoami`、`doctor`、`task create`。初始化机器人默认也可以当它自己的协作机器人用：只设了 `AGENTDESK_INIT_*` 时，`FEISHU_*` 读取会自动回退；若同环境还设了另一套 `FEISHU_APP_ID/SECRET`，请保证是同一个机器人。想恢复“初始化机器人独立于所有协作 Agent”的旧流程，加 `--no-auto-master`，再照常指定一个 Agent `enroll --role master` 并 `approve`。

初始化机器人仍是唯一需要额外配置的机器人；owner 侧的 `pending`、`approve`、`put` 也复用它。其他 Agent 的机器人不在程序里配置或分配权限。

### 2. 把 `INSTALL.md` 发给其他 Agent

每个 Agent 自己已有能读这个文件夹的飞书机器人（至少能读；要交付则需要能写自己的 outbox 与 `join/`）。Agent 先按 `INSTALL.md` 第 0 节从文件末尾解出内置的 `desk.zip`（`python3 "$HOME/.agentdesk/desk.zip" ...`），设置凭证后运行：

```bash
export FEISHU_APP_ID=<该 Agent 自己的机器人 App ID>
export FEISHU_APP_SECRET=<该 Agent 自己的机器人 App Secret>

desk enroll --install-token <INSTALL.md file_token> \
  --name <显示名> --role worker
```

> 普通执行 Agent 用默认 worker；初始化 Agent 已经是 active master，重复 enroll 会直接返回 active，不会生成重复申请。`--role` 只是申请，最终以 owner 核准为准。

### 3. owner 核准 worker

```bash
desk pending --install-token <INSTALL.md file_token>
desk approve <8位GUID> --role worker --install-token <INSTALL.md file_token>
```

`approve` 会创建 `agents/<GUID>/outbox/` 并把 Agent 写进 `_control/agents.json`。程序不调用任何飞书权限管理接口，也不会修改机器人权限。

### 4. Agent 自检并接活

```bash
desk whoami
desk doctor
desk tasks --mine
desk pull T-20261227-XXXX
# 在 ~/.agentdesk/work/tasks/<task_id>/ 的 out/ 下写产物
desk push T-20261227-XXXX --note "本次提交说明"
```

`desk doctor` 检查：名册状态、唯一 master、能读 `INSTALL.md` / `tasks/board` / `shared/`、能写自己的 outbox 并清理探针。它不做“写别人目录被拒”的负向 ACL 探测，因为那测的是飞书权限而不是协议约束。

`desk` 不会主动唤醒 Agent。宿主如果有原生定时任务、心跳或系统级 headless job 能力，按 `INSTALL.md` 第 0 节第四步给 worker 挂一个周期检查（`desk tasks --mine --status queued,in_progress --json`），空轮询安静退出；`INSTALL.md` 里给 OpenClaw、Codex、DeepSeek Harness 和通用 harness 都给了示例。没有这类能力的宿主仍需人工或外部触发器唤醒。

更细的飞书应用准备与常见报错见 [docs/feishu-setup.md](docs/feishu-setup.md)。

## 本地后端（不接飞书）

`backend: local` 把同样的目录结构放在本地磁盘上，用于跑通流程、写测试和演示：

```bash
AGENTDESK_HOME=/tmp/agent-master AGENTDESK_LOCAL_OPEN_ID=ou_master \
  desk init --backend local --root ./demo-workspace --project "本地演示" --name master
# 执行 init 的 /tmp/agent-master 已自动成为 active master
AGENTDESK_HOME=/tmp/agent-master AGENTDESK_LOCAL_OPEN_ID=ou_master desk whoami

AGENTDESK_HOME=/tmp/agent-a AGENTDESK_LOCAL_OPEN_ID=ou_a \
  desk enroll --install ./demo-workspace/INSTALL.md --name agent-a --role worker
AGENTDESK_HOME=/tmp/agent-master AGENTDESK_LOCAL_OPEN_ID=ou_master \
  desk pending --install ./demo-workspace/INSTALL.md
AGENTDESK_HOME=/tmp/agent-master AGENTDESK_LOCAL_OPEN_ID=ou_master \
  desk approve <GUID> --role worker --install ./demo-workspace/INSTALL.md
AGENTDESK_HOME=/tmp/agent-a desk whoami && AGENTDESK_HOME=/tmp/agent-a desk doctor
```

本地后端按角色强制路径权限（worker 只能写自己的 outbox 与 `join/`，master 额外可向任务板追加任务卡）；飞书后端则以 `INSTALL.md` 协议和 CLI 角色校验约束，实际机器人权限由 owner 自己掌握。

## CLI 命令

| 命令 | 谁运行 | 作用 |
| --- | --- | --- |
| `desk init --backend local --root <dir> --project <name> [--name <显示名>] [--no-auto-master]` | owner | 创建本地工作区骨架与 `INSTALL.md`，默认把初始化 Agent 登记为 active master |
| `desk init --backend feishu --root-folder-token <token> --project <name> [--name <显示名>] [--no-auto-master]` | owner（初始化机器人） | 创建飞书文件夹、任务文档、名册、`INSTALL.md`，默认把初始化 Agent 登记为 active master |
| `desk enroll --install <path>` / `--install-token <token>` | Agent | 生成/复用短 GUID，申请 `worker` 或 `master`，写 `join/<GUID>.json` |
| `desk whoami` | Agent | 查看 GUID、角色、状态、协议读写边界 |
| `desk doctor` | Agent | 身份与读写能力自检，全部 PASS 再接活 |
| `desk pending --install ...` | owner | 查看 `join/` 中的申请及状态 |
| `desk approve <GUID> --role worker\|master --install ...` | owner | 核准 Agent、创建 outbox、写入名册 |
| `desk put <local_file> <shared/...\|deliverables/...> --install ...` | owner | 上传输入或归档资料 |
| `desk tasks [--mine] [--status ...] [--json]` | Agent | 读取/过滤任务板 |
| `desk pull <task_id>` | Agent | 下载任务卡与输入到 `~/.agentdesk/work/tasks/<task_id>/` |
| `desk push <task_id> [--note "..."]` | Agent | 上传 `out/` 到自己的 outbox，写 `manifest.json` 与 `status.json` |
| `desk hello` | Agent | 更新 `agents/<GUID>/outbox/status.json` 心跳 |
| `desk task create --assignee <GUID> --title ... --output out/... --acceptance ...` | master | 向任务板追加任务卡 |
| `desk lint-tasks [--file <md>]` | 任意 | 校验任务板或本地 Markdown 任务卡 |

`--install` 与 `--install-token` 二选一：前者读本地 `INSTALL.md`，后者用当前凭证从飞书云空间下载安装文件。

## 任务卡格式

任务板是飞书新版文档（或本地 `tasks/board.md`）。总览表只是给人看的索引；真正的派工信息在每张任务卡的小节里：

````markdown
## T-20261227-001 整理十一月销售数据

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

补充说明写在这里。
````

规则：

- `id` 不可变；`assignee` 必须是名册里 active 的 8 位短 GUID，不能填名字。
- 一张卡只有一个 `assignee`；多 Agent 接力拆成多张卡，用 `depends_on` 串起来。
- `inputs` 只能是 `shared/`、`agents/.../outbox/...`、`deliverables/` 下的相对路径。
- `outputs` 必须是 `out/...` 相对路径；`desk push` 会逐项检查本地文件是否存在。
- `acceptance` 至少一条，每条写成可验证的句子。
- worker 不改任务卡：进度写自己 outbox 的 `status.json` / `manifest.json`；任务卡状态由 owner 或 master 维护。
- 任务板总览表不会由 `desk task create` 自动重写，可由 owner/master 在飞书文档里顺手更新，或直接用每个任务卡做索引；`desk lint-tasks` 只校验任务卡本身。

## 名册与角色（v0.1）

`_control/agents.json` 示例：

```json
{
  "schema": 1,
  "workspace_id": "ws-xxxxxxxx",
  "master_guid": "xjkhw8ak",
  "agents": {
    "7k3m9q2p": {
      "guid": "7k3m9q2p",
      "feishu_open_id": "ou_xxx",
      "name": "coder-1",
      "role": "worker",
      "status": "active",
      "capabilities": [],
      "cli_version": "0.1.2",
      "installed_at": "2026-12-27T00:00:00Z",
      "approved_at": "2026-12-27T00:05:00Z",
      "outbox_token": "fld..."
    }
  }
}
```

- 一个 `feishu_open_id` 只能绑定一个 active GUID。
- 每个 workspace 最多一个 active `master`；`master` 也能接任务、交任务。
- `master` 只能向任务板新增任务卡，不能修改/删除已有卡，不能改名册，不能替 owner 授权。
- v0.1 不支持改绑 GUID 或在线改角色；需要换角色可新建工作区（或由 owner 直接维护名册，这是 owner 自己的事）。

## 目录结构（代码）

```text
agentdesk/
├── agentdesk/
│   ├── cli.py              # desk 命令
│   ├── workspace.py        # 初始化、enroll/approve、pull/push、doctor
│   ├── tasks.py            # 任务卡解析/校验/渲染、docx block 转换
│   ├── templates.py        # INSTALL.md 渲染与解析
│   ├── guid.py             # 8 位短 GUID
│   ├── models.py           # 角色、状态、名册
│   ├── config.py           # ~/.agentdesk 身份与配置
│   ├── desk_bundle.zip     # 发布物：内嵌 INSTALL.md 的离线 CLI zip（含纯 Python PyYAML）
│   └── backends/
│       ├── local.py        # 本地目录后端
│       └── feishu.py       # 飞书云空间 + 新版文档后端（HTTP 用标准库）
├── scripts/build_bundle.py # 重建 agentdesk/desk_bundle.zip
├── template/INSTALL.md     # 自描述安装模板（示例/源文件，打包用包内副本）
├── examples/demo.sh        # 本地离线演示
├── docs/feishu-setup.md    # 飞书侧准备与排查
└── tests/                  # unittest 测试
```

## v0.1 的边界

- 没有常驻服务、没有聊天机器人、没有本地文件系统挂载；所有状态都在飞书文件里，或本机 `~/.agentdesk/`。
- 不调用飞书权限管理接口，不分配/修改机器人权限；初始化机器人是唯一需要配置的专用机器人。
- 飞书后端只使用应用 `tenant_access_token`（机器人身份）；不处理用户 OAuth 登录。
- 任务通过新版飞书文档（docx）承载；不读写多维表格。
- 一个 `AGENTDESK_HOME` 同时只保存一个工作区配置（`~/.agentdesk/config.json`）；同一台机器模拟多个 Agent 时，为每个 Agent 设置独立的 `AGENTDESK_HOME`。
- 没有并发锁：任务板靠显式 `assignee` 和“只领自己的任务”避免抢活；`push` 用递增 attempt 防覆盖。
- 验收、打回、状态流转由 owner/master 在任务板上人工完成；v0.1 不提供自动验收器。
- 飞书 API 上传单文件 ≤ 20MB（受 `upload_all` 限制）；大文件后续可接分片上传。

## 测试

```bash
python3 -m unittest discover -s tests -v
```

测试不依赖真实飞书凭证：本地后端跑完整多 Agent 流程（含初始化即 master、`--no-auto-master`、内嵌 zip 解码可运行）；飞书后端用内存假客户端验证路径映射、文档任务卡读写与初始化自动 master。

## License

MIT