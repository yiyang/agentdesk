# 给初始化 Agent 的安装指引（master 自举）

这份指引给拿到“仓库地址 + 目标飞书文件夹”的 Agent 使用。照着做完，你会成为这个工作区的 master，并产出一篇可以直接转给 worker 的 `INSTALL` 飞书文档。

整套流程不需要上传普通文件到飞书文件夹，只需要你已有的这些能力：创建/列出文件夹、创建和读写飞书 DocX、执行本地 Python 脚本。所有 token 都只存在你正在创建的飞书文档里，不要写进公共仓库或公开回复。

## 开始前

- **安装位置只由 owner 指定的目标文件夹决定**。先确认根文件夹 token 或链接，不要建到它的父目录，也不要另建一个新的根目录。
- 如果目标文件夹里已有旧版 `AgentDesk` 产物（例如旧的 `tasks`、`shared`、`agents`、`deliverables`、旧任务板、旧 `INSTALL`），复用这些同名文件夹和文档并清空旧内容；不要留下两套混在一起的说明。旧版可能有的 `join/`、`_control/` 目录不参与本协议，可以忽略或清理。
- 目标文件夹下最终只保留下面这套结构：

```text
<目标根文件夹>/
├── INSTALL                （DocX）
├── tasks/
│   └── 任务板              （DocX）
├── agents/
│   └── 协作日志            （DocX）
├── shared/                （文件夹）
└── deliverables/          （文件夹）
```

## 第一步：准备文件夹

在目标根文件夹下创建或复用 4 个子文件夹：`tasks`、`shared`、`agents`、`deliverables`。记下它们的 token。

## 第二步：创建三篇 DocX

在对应位置创建或复用这 3 篇飞书文档，标题用括号里的名字：

- 根目录：`INSTALL` — 得到 `install_token`
- `tasks/`：`任务板` — 得到 `task_board_token`
- `agents/`：`协作日志` — 得到 `journal_token`

如果复用旧文档，稍后写入前先清空旧内容。现在的文档内容可以先留空。

## 第三步：渲染工作区文档

把本仓库 clone 或下载到本地，在仓库根目录执行。把尖括号里的值换成你刚刚拿到的真实 token：

```bash
python3 scripts/render_v2.py \
  --project "<项目名，例如：协作工作区>" \
  --summary "<一句话说明这个工作区做什么>" \
  --master-name "<你的显示名>" \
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

脚本会生成随机但固定的 master GUID 和 workspace_id，并在输出目录写出这四个文件：

- `INSTALL.md`：写入根目录 `INSTALL` 文档的完整内容
- `task_board_seed.md`：写入 `任务板` 文档的初始内容
- `journal_seed.md`：写入 `协作日志` 文档的初始内容（包含你的 master JOIN 事件）
- `master_identity.json`：你的 master 身份，保存到本地持久目录（不要放进公共仓库）

脚本会把 GUID、workspace_id 和文件路径打印出来。**记住 master GUID**；之后不要重新生成。

## 第四步：把内容写进飞书文档

按你的文档工具的方式，把三个文件的内容完整写进对应的 DocX：

1. `journal_seed.md` → `agents/协作日志`（清空旧内容后写入）
2. `task_board_seed.md` → `tasks/任务板`（清空旧内容后写入）
3. `INSTALL.md` → 根目录 `INSTALL`（清空旧内容后写入）

注意：

- 务必把 `INSTALL.md` 的全部章节写进 `INSTALL` 文档，不要只写摘要或链接；它要能独立让 worker 按说明完成自注册和工作。
- 保留标题、代码块和 YAML 字段；不要把 `INSTALL.md` 作为附件挂上去，正文必须是可读的文档内容。
- 不要漏掉顶部 YAML 元数据块。
- 不要修改文档里的 token 或 GUID。

## 第五步：回读校验

写完以后，重新读取三篇文档并检查：

- `INSTALL` 顶部 YAML 里的 `workspace_id`、`master.guid` 与 `master_identity.json` 一致；
- `INSTALL` 中没有残留的 `{{` 占位符；
- `agents/协作日志` 末尾有你的 master JOIN 事件，`guid` 与 `master.guid` 一致、`role: master`；
- `tasks/任务板` 有标题和“暂无任务”的说明；
- 3 个文档 token、4 个文件夹 token 都能正常访问。

任何一项不通过就修复后再向 owner 报告；不要假装完成。

## 第六步：告诉 owner

用简短消息返回：

```text
已装好。
工作区：<项目名>（workspace_id: <workspace_id>）
我（master）：<显示名> / GUID: <master GUID>
INSTALL 文档：<文档链接>（token: <install_token>）
任务板：<文档链接>（token: <task_board_token>）
协作日志：<文档链接>（token: <journal_token>）
worker 安装方式：把 INSTALL 文档链接直接发给 worker，让它读完后按第 1 节自注册。
值守提醒：如果你允许，我可以创建一个定时唤醒任务，周期检查协作日志和任务板；需要你明确授权后我再创建。
```

## 第七步：定时唤醒（可选，但建议）

如果宿主支持定时任务、cron 或后台非交互任务，并且 owner 明确授权，创建一个每 5–10 分钟运行一次的唤醒，提示自己执行：

> 你是本工作区 master。读取 INSTALL、协作日志和任务板，按 INSTALL 第 5 节处理待验收任务和处理 owner 新任务；没有变化就输出 `NO_REPLY`，不要写任何文档。

如果 owner 没有授权或宿主不支持，就不要创建；只等 owner 消息唤醒。

## 边界

- 不要调用或修改飞书权限设置之外的系统配置；权限由 owner 管理。
- 不要把真实 token、密钥、本地路径写进公共仓库、Release 说明或公开文档。
- 如果 owner 以后还要新增 worker：只需把 `INSTALL` 文档链接发给它，不需要重新初始化。