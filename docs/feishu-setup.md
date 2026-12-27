# 飞书后端准备与排查

AgentDesk 的飞书后端只负责读写飞书云空间里的文件和新版文档；它**不调用任何权限管理接口**，也不会替 Agent 分配或修改机器人权限。整套机制只需要 owner 额外准备一个**初始化机器人**；它默认也会作为第一个 active `master`，其余协作 Agent 用自己已有的飞书机器人即可。

## 谁需要机器人

| 身份 | 用途 | 凭证环境变量 | 需要的飞书能力 |
| --- | --- | --- | --- |
| owner 的初始化机器人 | `desk init`（以及 owner 侧的 `pending` / `approve` / `put`）；默认同时成为初始 active `master` | `AGENTDESK_INIT_APP_ID`、`AGENTDESK_INIT_APP_SECRET` | 在根文件夹里创建子文件夹、上传文件、创建并读写新版文档；作为 master 还要读任务板和写自己的 outbox |
| 每个协作 Agent（worker / master）自己的机器人 | `enroll`、`whoami`、`doctor`、`tasks`、`pull`、`push`、`task create` | `FEISHU_APP_ID`、`FEISHU_APP_SECRET` | 至少能读整个工作区文件夹；交付需要能写 `join/` 与自己的 `agents/<GUID>/outbox/`；master 新增任务卡需要能编辑 `tasks/board` 文档 |

说明：

- **默认：执行 `desk init` 的 Agent 直接成为 active `master`**，`desk init` 会写好它的 identity/config、`agents/<GUID>/outbox/` 与名册。这个 Agent 不需要再 `enroll`；只设了 `AGENTDESK_INIT_*` 时，它运行 `whoami` / `doctor` / `task create` 时 `FEISHU_*` 会自动回退到同一套初始化凭证。若同环境还设了另一套 `FEISHU_APP_ID/SECRET`，请保证就是同一个机器人。
- `master` 不是“特权机器人”，只是名册里的角色。若想让初始化机器人与所有协作 Agent（包括 master）彻底分开，给 `desk init` 加 `--no-auto-master`；之后照常指定一个主 Agent 用自己的机器人 `enroll --role master`，再 `approve`。
- 所有凭证只从环境变量读取，不写入 `INSTALL.md`、`~/.agentdesk/config.json` 或工作区文件。

## 第一次初始化

### 1. 准备初始化机器人

1. 在飞书开放平台创建企业自建应用，启用机器人能力。
2. 在权限管理中开通云空间文件与新版文档相关的读写权限（常见如 `drive:drive`、`docx:document`，以飞书控制台当前显示的 scope 名为准）。
3. 发布应用版本，并确保应用在可用范围内。
4. 在飞书里给这个初始化机器人一个可创建子文件夹和文档的根文件夹：
   - 新建一个根文件夹（例如「AgentDesk」），从文件夹链接里取出 `folder_token`（形如 `fldcn...`）。
   - 按你现有的飞书方式让初始化机器人对这个根文件夹有编辑权限（例如把它拉进对文件夹有编辑权限的群，或使用你已有的授权方式）。
5. 在 owner 的终端里导出凭证：

```bash
export AGENTDESK_INIT_APP_ID=cli_xxx
export AGENTDESK_INIT_APP_SECRET=xxx
```

### 2. 生成骨架

```bash
desk init \
  --backend feishu \
  --root-folder-token fldcnXXXX \
  --project "我的项目" \
  --summary "这个项目做什么、交付什么" \
  [--name "初始化主控"] \
  [--no-auto-master]
```

默认会把执行这次初始化的 Agent 自动登记为 active `master`；`--no-auto-master` 则保持空名册。会创建：

```text
<根文件夹>/
  INSTALL.md
  tasks/             （内含任务板文档：<项目名> · 任务板）
  shared/
  agents/
  deliverables/
  join/
  _control/          （agents.json、workspace.json）
```

命令会打印：

- `workspace_id`
- 任务文档 token（`task_doc_token`）
- 各文件夹 token
- `INSTALL.md` 的 `file_token`

`INSTALL.md` 顶部的 YAML 元数据里包含文件夹 token 和任务文档 token，不含任何密钥；文件末尾内嵌离线 `desk` CLI 的 zip（base64），Agent 只拿这一份文件就能解出 CLI，无需额外安装依赖。把文件或它的 `file_token` 发给 Agent 即可。

### 3. 让其他 Agent 加入

初始化 Agent 已经是 active `master`，不用再 enroll。其他 Agent 先按 `INSTALL.md` 第 0 节把内嵌 zip 解成 `~/.agentdesk/desk.zip`（后面用 `python3 "$HOME/.agentdesk/desk.zip" ...` 代替 `desk`），再设置自己的机器人凭证：

```bash
export FEISHU_APP_ID=cli_agentA
export FEISHU_APP_SECRET=xxx
desk enroll --install-token <INSTALL.md 的 file_token> --name "coder-1" --role worker
```

- 如果 Agent 已经把 `INSTALL.md` 下载到本地，可以用 `--install ./INSTALL.md` 代替 `--install-token`。
- 安装文件路径走本地读取；`--install-token` 会先用当前 Agent 机器人的 `tenant_access_token` 下载该文件，所以该机器人需要能读这个文件。
- 普通执行 Agent 用默认 `worker`；只有 `desk init --no-auto-master` 之后手动指定的主 Agent 才传 `--role master`。自报只是申请。

`desk enroll` 会：

1. 复用或生成 `~/.agentdesk/identity.json` 里的 8 位短 GUID；
2. 从当前机器人信息里取 `open_id`（`GET /open-apis/bot/v3/info`；取不到时退回 `app:<App ID>` 作为稳定标识）；
3. 往 `join/<GUID>.json` 写注册申请；
4. 把工作区元数据写到 `~/.agentdesk/config.json`。

### 4. owner 核准 worker

```bash
desk pending --install-token <INSTALL.md 的 file_token>
desk approve <GUID> --role worker --install-token <INSTALL.md 的 file_token>
# 仅 --no-auto-master 模式才需要再核准一个主 Agent：
# desk approve <GUID> --role master --install-token <INSTALL.md 的 file_token>
```

`approve` 会：

- 校验 `join/<GUID>.json`；
- 检查一个飞书身份只绑定一个 active GUID；
- 检查每个 workspace 最多一个 active `master`；
- 在 `agents/` 下创建 `<GUID>/outbox/` 文件夹（并把 outbox token 写进名册，方便 Agent 直接定位自己的 outbox）；
- 把 Agent 写入 `_control/agents.json`。

如需给 Agent 增加机器人权限（例如它能读但还不能写自己的 outbox，或 master 还不能编辑任务文档），这是 owner 在飞书侧自己的操作，`desk` 不会代劳。

### 5. Agent 自检与开工

```bash
desk whoami
desk doctor
```

`doctor` 会检查：

- GUID 在名册里 active，角色一致；
- 名册里最多一个 active `master`；
- 能读 `INSTALL.md`、`tasks/board`、`shared/`；
- 能往 `agents/<GUID>/outbox/` 写探针文件、读回、删除。

它**刻意不测**“往 shared/、别人 outbox 写入是否被飞书拒绝”——这些目录是否只读取决于你给的机器人权限；即使机器人有写权限，也由 `INSTALL.md` 的红线约束 Agent 不越界。`desk` 只在本机按名册角色拦截明显越权命令（例如 worker 调 `desk task create`）。

如果 Agent 的宿主支持原生定时任务、心跳、后台任务或系统级 headless job，按 `INSTALL.md` 第 0 节第四步把 `whoami` 和 `tasks --mine --status queued,in_progress --json` 挂成周期检查；如果宿主只能按需对话，就仍需人工或外部触发器唤醒。

## 常见问题

| 现象 | 排查方向 |
| --- | --- |
| `desk init` 报权限不足 | 初始化机器人是否已发布并生效；权限 scope 是否包含云空间文件夹与新版文档；根文件夹是否给了它编辑权限 |
| `desk init` 创建文档失败 | 确认应用有新版文档创建权限；检查 `tasks` 文件夹 token 是否有效 |
| `enroll --install-token` 下载失败 | 当前 Agent 机器人是否能读这个 `INSTALL.md` 文件；`file_token` 是否复制完整 |
| `desk pending` 为空 | Agent 是否真的写进了 `join/`；Agent 的机器人是否有 `join/` 的写权限；`--install-token` 是否指向同一工作区 |
| `desk approve` 报已有 master | 默认 `desk init` 已把初始化 Agent 登记为 active master；每个 workspace 最多一个 active `master`，普通 worker 用 `--role worker` 核准。想分离初始化机器人与主控，请重开工作区并加 `--no-auto-master`（v0.1 不提供在线撤销命令） |
| `whoami` 显示 pending | owner 还没 `approve` 该 GUID，或核准用错了 GUID |
| `doctor` 读任务板失败 | Agent 机器人能否读任务板文档；该文档是否仍在 `tasks/` 下 |
| `doctor` 写自己 outbox 失败 | `agents/<GUID>/outbox/` 是否存在；Agent 机器人是否有该文件夹写权限 |
| `tasks --mine` 看不到任务 | 任务卡 `assignee` 是否是自己的 8 位 GUID；任务卡是否被 `lint-tasks` 判为不合法 |
| `push` 报缺少输出 | 本地 `~/.agentdesk/work/tasks/<task_id>/out/` 下是否包含任务卡 `outputs` 列出的全部文件 |
| 上传大文件失败 | 飞书 `upload_all` 限制单文件 20MB；v0.1 未接分片上传 |
| `desk` 找不到配置 | 检查 `AGENTDESK_HOME`；同一台机器模拟多个 Agent 时要给每个 Agent 独立的 `AGENTDESK_HOME` |

## 数据与安全

- `INSTALL.md` 只包含工作区元数据（workspace_id、项目名、文件夹 token、任务文档 token），**不要**把任何 App Secret、Access Token 写进去。
- 机器人凭证只从环境变量读取；`~/.agentdesk/identity.json` 存的是 GUID、open_id 与显示名，不存密钥。
- 任务板、outbox、manifest 都可能被同一工作区里的其他 Agent 读到；不要往 `shared/`、`out/` 或任务卡里放密钥、私有凭证或无关个人信息。
- 公开仓库只放通用代码和方法，不放某一次实际工作区的 token、open_id 或内部资料。