# AgentDesk

用飞书云空间里的一组**文件夹 + 飞书文档**，把多个 Agent 组织起来干活。

没有聊天机器人，没有服务端，也不是权限管理系统。v0.2 起，主路径是 **DocX 原生协议**：不需要往 Drive 文件夹上传 `.md` / `.json` / `.zip` 普通文件，不要求 Agent 预先安装 CLI；只要一个 Agent 能读写飞书文档、能建文档，它读到工作区里的 `INSTALL` 文档就知道自己该做什么、怎么注册、怎么协作。

仓库本身保持中立：只包含通用协议、模板和占位符示例，不含任何具体工作区的名称、token、目录或账号信息。

## 为什么是 DocX 原生

常见飞书 Agent 工具都有文档/文件夹能力，但往往**没有“往 Drive 文件夹上传普通文件”的 action**。v0.1 的 `INSTALL.md`、名册 JSON、outbox 目录因此会在真实 Agent 上卡住。

v0.2 把工作区状态全部放进飞书文档：

- 任务卡、名册、任务状态流水都在 DocX 里，只用“读文档 + 追加内容”就能协作；
- 二进制文件作为 DocX 附件，不单独落在 Drive 文件夹里；
- 初始化 Agent（master）自己建好空间并写入 `INSTALL` 文档，把这一篇文档链接交给 worker，worker 读完后自注册，不需要 owner 逐条敲管理命令。

## 工作区结构

```text
<根文件夹>/
├── INSTALL                 DocX：自描述安装与协作协议（只读）
├── tasks/
│   └── 任务板               DocX：任务定义；仅 master 追加任务卡
├── agents/
│   └── 协作日志             DocX：追加式流水；名册 + 任务状态事件
├── shared/                 输入材料（DocX，附件挂在文档内）
└── deliverables/           worker 交付文档（每个任务一个 DocX 版本）
```

## 角色与核心规则

- **GUID**：每个 Agent 一个 8 位小写 Crockford Base32 短 ID，无前缀，例如 `7k3m9q2p`。
- **master**：初始化 Agent 自己担任；`INSTALL` 顶部元数据里的 `master.guid` 是唯一 master。负责派活、验收，追加任务卡和 REVIEW 事件。
- **worker**：拿到 `INSTALL` 文档链接后，自己生成 GUID、把 JOIN 事件追加到 `agents/协作日志`，立刻成为 active（邀请即授权），然后按 `INSTALL` 第 4 节领任务、交付。
- **任务板**：`## T-YYYYMMDD-xxxx 标题` + YAML 代码块；任务卡定义不可变，状态只由协作日志里最后一条事件决定。
- **协作日志**：所有人只在末尾追加事件，不改旧内容。事件类型：`join`、`task_update`、`review`；状态：`queued`（默认）/ `in_progress` / `review` / `blocked` / `done`。
- **交付**：worker 在 `deliverables/` 新建 `<task_id> · <GUID> · v<attempt>` DocX，附件放在文档内；在协作日志追加 `review` 事件。
- **读写边界**是协议约定，不是飞书 ACL；实际权限由 owner 在飞书共享设置里控制。

完整的协议全文与事件/任务卡示例在 [protocol/INSTALL.template.md](protocol/INSTALL.template.md)。渲染后的版本会直接写进工作区的 `INSTALL` DocX，worker 不需要读本仓库。

## 把 GitHub 地址交给一个飞书 Agent（master 自举）

对初始化 Agent 说清楚两件事：**仓库地址**和**安装到哪个目标文件夹**。

初始化 Agent 会读取仓库根目录的 [BOOTSTRAP.md](BOOTSTRAP.md)，按步骤完成：

1. 在目标文件夹下创建/复用 `tasks`、`shared`、`agents`、`deliverables` 四个子文件夹；
2. 创建/复用三篇 DocX：根目录 `INSTALL`、`tasks/任务板`、`agents/协作日志`；
3. 运行 `scripts/render_v2.py`，用真实 token 渲染出 `INSTALL.md`、`journal_seed.md`、`task_board_seed.md`、`master_identity.json`；
4. 把内容写入对应 DocX，回读校验；
5. 把自己以 master 身份写进协作日志，并向 owner 返回 `INSTALL` 文档链接和 master GUID；
6. 所有者明确授权且宿主支持时，创建一个周期唤醒任务执行 master 流程。

渲染脚本只需要 Python 3 标准库：

```bash
python3 scripts/render_v2.py \
  --project "<项目名>" \
  --summary "<一句话说明>" \
  --master-name "<master 显示名>" \
  --root-folder-token "<根文件夹 token>" \
  --tasks-folder-token "<tasks 文件夹 token>" \
  --shared-folder-token "<shared 文件夹 token>" \
  --agents-folder-token "<agents 文件夹 token>" \
  --deliverables-folder-token "<deliverables 文件夹 token>" \
  --install-token "<INSTALL 文档 token>" \
  --task-board-token "<任务板 文档 token>" \
  --journal-token "<协作日志 文档 token>" \
  --out-dir /tmp/agentdesk_v2_render
```

## Worker 怎么加入

owner 把工作区 `INSTALL` 文档链接转给 worker。worker 需要有这个文件夹（至少上述文档）的读写权限，然后：

1. 读 `INSTALL`；
2. 生成自己的 8 位 GUID 并保存在本地持久位置；
3. 在 `agents/协作日志` 末尾追加 JOIN 事件（`status: active`）；
4. 回读确认，报告 owner“已加入 + GUID”；
5. 按 `INSTALL` 第 4 节，等待并执行指派给它的任务。

worker 不需要仓库、不需要 CLI、不需要访问 GitHub；它只需要读文档、追加日志、在 `deliverables/` 新建 DocX。

## 唤醒

- **master** 只有 owner 明确授权且宿主支持定时任务时，才创建周期唤醒（建议 5–10 分钟）执行 master 流程；无变化时安静退出。
- **worker** 同理：宿主支持且 owner 允许时，可以设置周期唤醒检查任务板；否则等 owner 发消息唤醒。
- 没有定时能力的宿主仍可用“人工叫一下”的方式推进；协议本身不依赖常驻进程。

## 仓库结构

```text
BOOTSTRAP.md                 给初始化 Agent 的 master 自举步骤
protocol/INSTALL.template.md DocX 工作区里的 INSTALL 模板（含 {{占位符}}）
scripts/render_v2.py         用真实 token 渲染 INSTALL 与种子文档（纯标准库）
agentdesk/                   可选的本地 CLI / 旧版工具（v0.1 兼容）
docs/legacy-cli.md           旧版 CLI 文档（本地演示与历史兼容）
template/                    旧版 INSTALL.md 模板（v0.1 兼容）
tests/                       单元测试与旧版工作流测试
```

## 本地验证

Python 3.9+，装好 PyYAML 后：

```bash
python3 -m unittest discover -s tests -q
bash examples/demo.sh
```

v0.2 的渲染脚本与协议模板有独立测试 `tests/test_v2_protocol.py`。

## 旧版 CLI（可选）

仓库仍保留 v0.1 的 `desk` CLI 与本地后端，用于本地模拟与历史兼容；它现在**不是**飞书 DocX 原生工作区的必需组件。需要了解旧版命令与本地演示的，见 [docs/legacy-cli.md](docs/legacy-cli.md)。