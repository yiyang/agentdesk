"""Command line entry point for ``desk``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import workspace as ws
from .config import agentdesk_home
from .errors import DeskError


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _table(rows: list[dict[str, str]], columns: list[tuple[str, str]]) -> str:
    widths = {key: len(title) for key, title in columns}
    for row in rows:
        for key, _ in columns:
            widths[key] = max(widths[key], len(str(row.get(key, ""))))
    header = "  ".join(title.ljust(widths[key]) for key, title in columns)
    sep = "  ".join("-" * widths[key] for key, _ in columns)
    lines = [header, sep]
    for row in rows:
        lines.append("  ".join(str(row.get(key, "")).ljust(widths[key]) for key, _ in columns))
    return "\n".join(lines)


def _add_install_args(parser: argparse.ArgumentParser, required: bool = True) -> None:
    group = parser.add_mutually_exclusive_group(required=required)
    group.add_argument("--install", help="本地 INSTALL.md 路径")
    group.add_argument("--install-token", help="飞书云空间里 INSTALL.md 的 file_token")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="desk",
        description="AgentDesk：基于飞书云空间的共享工作区 + 多 Agent 协作 CLI",
    )
    parser.add_argument("--version", action="version", version=f"agentdesk {ws.VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser("init", help="owner 创建新工作区")
    p_init.add_argument("--backend", required=True, choices=("local", "feishu"))
    p_init.add_argument("--project", required=True)
    p_init.add_argument("--summary", default="")
    p_init.add_argument("--root", help="local backend 的根目录")
    p_init.add_argument("--root-folder-token", help="feishu backend：已有根文件夹 token（owner 应用需有编辑权限）")
    p_init.add_argument("--name", help="初始化 Agent 的显示名（默认取机器人名/身份名）")
    p_init.add_argument("--open-id", help="local backend：初始化 Agent 的本地身份标识（默认本地用户）")
    p_init.add_argument(
        "--no-auto-master",
        action="store_true",
        help="不把执行初始化的 Agent 自动登记为 master（保留空名册，稍后手工 enroll/approve）",
    )

    # enroll
    p_enroll = sub.add_parser("enroll", help="Agent 读取 INSTALL.md，上报 GUID 与申请角色")
    _add_install_args(p_enroll, required=True)
    p_enroll.add_argument("--name", help="显示名；默认用飞书应用名或 local 用户名")
    p_enroll.add_argument("--role", default="worker", choices=("worker", "master"))
    p_enroll.add_argument("--open-id", help="local backend 模拟用的稳定身份（也可用 AGENTDESK_LOCAL_OPEN_ID）")
    p_enroll.add_argument("--json", action="store_true")

    # whoami
    sub.add_parser("whoami", help="查看当前身份、角色与权限")

    # doctor
    p_doctor = sub.add_parser("doctor", help="权限与身份自检")
    p_doctor.add_argument("--json", action="store_true")

    # tasks
    p_tasks = sub.add_parser("tasks", help="列出任务")
    p_tasks.add_argument("--mine", action="store_true", help="只看指派给当前 GUID 的任务")
    p_tasks.add_argument("--status", help="按状态过滤，逗号分隔，例如 queued,blocked")
    p_tasks.add_argument("--json", action="store_true")

    # pull
    p_pull = sub.add_parser("pull", help="拉取任务卡与输入到本地工作目录")
    p_pull.add_argument("task_id")
    p_pull.add_argument("--json", action="store_true")

    # push
    p_push = sub.add_parser("push", help="提交本地产出到自己的 outbox 并写 manifest")
    p_push.add_argument("task_id")
    p_push.add_argument("--note", default="", help="本次提交说明")
    p_push.add_argument("--json", action="store_true")

    # hello
    p_hello = sub.add_parser("hello", help="更新自己的 outbox status.json 心跳")
    p_hello.add_argument("--json", action="store_true")

    # task create
    p_task = sub.add_parser("task", help="任务卡操作（master）")
    task_sub = p_task.add_subparsers(dest="task_command", required=True)
    p_create = task_sub.add_parser("create", help="向任务板追加任务卡")
    p_create.add_argument("--assignee", required=True, help="名册中 active 的 8 位短 GUID")
    p_create.add_argument("--title", required=True)
    p_create.add_argument("--input", dest="inputs", action="append", default=[], help="可重复，例如 shared/brief.md")
    p_create.add_argument("--output", dest="outputs", action="append", default=[], help="可重复，例如 out/result.md")
    p_create.add_argument("--acceptance", action="append", default=[], help="可重复")
    p_create.add_argument("--depends-on", dest="depends_on", action="append", default=[], help="可重复，上游任务号")
    p_create.add_argument("--priority", default="P2")
    p_create.add_argument("--body", default="", help="任务卡正文，可省略")
    p_create.add_argument("--id", dest="task_id", help="手动指定任务号，默认自动生成")
    p_create.add_argument("--json", action="store_true")

    # lint-tasks
    p_lint = sub.add_parser("lint-tasks", help="校验任务板格式")
    p_lint.add_argument("--file", dest="file_path", help="校验本地 Markdown 文件（默认读任务板）")
    p_lint.add_argument("--json", action="store_true")

    # approve
    p_approve = sub.add_parser("approve", help="owner 核准 join 投递箱里的 Agent")
    p_approve.add_argument("guid")
    p_approve.add_argument("--role", required=True, choices=("worker", "master"))
    _add_install_args(p_approve, required=True)
    p_approve.add_argument("--json", action="store_true")

    # pending
    p_pending = sub.add_parser("pending", help="owner 查看 join 投递箱里的申请者")
    _add_install_args(p_pending, required=True)
    p_pending.add_argument("--json", action="store_true")

    # put
    p_put = sub.add_parser("put", help="owner 上传文件到 shared/ 或 deliverables/")
    p_put.add_argument("local_file")
    p_put.add_argument("dest", help="工作区相对路径，例如 shared/brief.md")
    _add_install_args(p_put, required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command
    try:
        if command == "init":
            if args.backend == "local" and not args.root:
                parser.error("local backend 需要 --root")
            if args.backend == "feishu" and not args.root_folder_token:
                parser.error("feishu backend 需要 --root-folder-token")
            result = ws.init_workspace(
                args.backend,
                args.project,
                args.summary,
                root=args.root,
                root_folder_token=args.root_folder_token,
                auto_master=not args.no_auto_master,
                name=args.name,
                open_id=args.open_id,
            )
            workspace = result["workspace"]
            master = result["master"]
            if args.backend == "local":
                install_ref = f"--install {workspace['root']}/INSTALL.md"
                print(f"已创建本地工作区：{workspace['workspace_id']}")
                print(f"根目录：{workspace['root']}")
                print(f"安装文件：{workspace['root']}/INSTALL.md（末尾已内嵌离线 desk CLI）")
            else:
                install_token = result["install_token"]
                install_ref = f"--install-token {install_token}"
                print(f"已创建飞书工作区：{workspace['workspace_id']}")
                print(f"任务文档 token：{workspace['task_doc_token']}")
                print(f"文件夹：{json.dumps(workspace['folders'], ensure_ascii=False)}")
                print(f"INSTALL.md file_token：{install_token}（末尾已内嵌离线 desk CLI）")
            if master:
                print(f"已自动登记初始化 Agent 为 active master：{master['name']} (GUID {master['guid']})")
                print(f"当前 AgentDesk home：{agentdesk_home()}；本机可直接运行 whoami / doctor / task create。")
                if args.backend == "feishu":
                    print("注意：自动 master 使用初始化机器人；若同时设置了 FEISHU_APP_ID/SECRET，请确保它与 AGENTDESK_INIT_* 是同一个机器人。")
            print("\n下一步：")
            if master:
                print("  1. 把 INSTALL.md 以 Agent 可读的形式发给其他 Agent（文件或 file_token）。")
                print("     Agent 按 INSTALL.md 第 0 节从内嵌 zip 解出 CLI，不需要 pip/GitHub/外网。")
                print("  2. 其他 Agent 运行（默认 worker）：")
            else:
                print("  1. 把 INSTALL.md 以 Agent 可读的形式发给各 Agent（文件或 file_token）。")
                print("     Agent 按 INSTALL.md 第 0 节从内嵌 zip 解出 CLI，不需要 pip/GitHub/外网。")
                print("  2. 先让指定的主 Agent 上报 master（其余 Agent 用 worker）：")
            print(f"     desk enroll {install_ref} --name <名字> " + ("--role worker" if master else "--role master"))
            print("  3. owner 查看申请：desk pending " + install_ref)
            print("     核准：desk approve <GUID> --role worker " + install_ref)
            print("     核准会创建 outbox 文件夹并写入名册；之后让 Agent 运行 desk whoami && desk doctor。")
            if master:
                print("  4. 任务安排由当前初始化 Agent（active master）执行：")
                print("     desk task create --assignee <worker_GUID> --title <标题> --output out/... --acceptance <验收>")
            else:
                print("  4. 用 desk approve <主Agent_GUID> --role master " + install_ref + " 核准主 Agent，再由它派任务。")
        elif command == "enroll":
            result = ws.enroll_agent(
                args.install, args.install_token, name=args.name, role=args.role, open_id=args.open_id
            )
            registration = result["registration"]
            if result.get("already_active"):
                if args.json:
                    _print_json({"state": "active", "registration": registration, "workspace": result["workspace"]})
                else:
                    print(f"当前身份已经是 active {registration['role']}：{registration['name']} / GUID {registration['guid']}")
                    print("无需重复 enroll；直接运行：desk whoami && desk doctor")
                return 0
            if args.json:
                _print_json({"state": "pending", "registration": registration, "workspace": result["workspace"]})
            else:
                print(f"已生成/复用身份并上报：GUID {registration['guid']}")
                print(f"申请角色：{registration['role']}（只是申请，最终以 owner 核准的名册为准）")
                print(f"显示名：{registration['name']}")
                print(f"工作区：{result['workspace']['project']} ({result['workspace']['workspace_id']})")
                print(f"配置目录：{agentdesk_home()}")
                print("\n下一步：")
                print("  1. 让 owner 运行：desk pending --install <INSTALL.md>  /  --install-token <token>")
                print(f"  2. owner 核准：desk approve {registration['guid']} --role {registration['role']} --install <INSTALL.md>")
                print("  3. 核准后运行：desk whoami && desk doctor")
        elif command == "whoami":
            payload = ws.whoami_payload()
            _print_json(payload)
            if payload.get("status") == "pending":
                print("\n状态为 pending：等待 owner 核准后再接活。", file=sys.stderr)
            elif payload.get("status") == "unregistered":
                print("\n尚未登记：检查 owner 是否已批准，或重新运行 desk enroll。", file=sys.stderr)
        elif command == "doctor":
            ctx = ws.load_agent_context(require_active=True)
            results = ws.run_doctor(ctx)
            failed = [item for item in results if not item[1]]
            if args.json:
                _print_json(
                    {
                        "ok": not failed,
                        "guid": ctx["agent"]["guid"],
                        "role": ctx["agent"]["role"],
                        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in results],
                    }
                )
            else:
                print(f"AgentDesk doctor — {ctx['agent']['guid']} / {ctx['agent']['role']}")
                for name, ok, detail in results:
                    mark = "PASS" if ok else "FAIL"
                    print(f"  [{mark}] {name}: {detail}")
                print("\n结果：" + ("全部通过，可以接活" if not failed else f"{len(failed)} 项失败，先停下修权限/身份"))
            if failed:
                return 1
        elif command == "tasks":
            result = ws.cmd_tasks(mine=args.mine, status_filter=args.status)
            if args.json:
                _print_json(result)
            else:
                tasks = result["tasks"]
                if not tasks:
                    print("没有符合条件的任务。")
                else:
                    rows = [
                        {
                            "id": t["id"],
                            "status": t["status"],
                            "priority": t.get("priority", ""),
                            "assignee": t["assignee"],
                            "title": t["title"],
                        }
                        for t in tasks
                    ]
                    print(_table(rows, [("id", "任务号"), ("status", "状态"), ("priority", "优先级"), ("assignee", "指派给"), ("title", "标题")]))
        elif command == "pull":
            result = ws.cmd_pull(args.task_id)
            if args.json:
                _print_json(result)
            else:
                print(f"已拉取 {args.task_id} 到：{result['task_dir']}")
                print(f"输入：{len(result['inputs'])} 个 -> {Path(result['task_dir']) / 'inputs'}")
                print(f"请把输出写到：{result['out_dir']}（任务卡要求的相对路径都在 out/ 下）")
                print(f"完成后运行：desk push {args.task_id} --note \"说明\"")
        elif command == "push":
            result = ws.cmd_push(args.task_id, note=args.note)
            if args.json:
                _print_json(result)
            else:
                print(f"已提交 {args.task_id}，attempt v{result['attempt']}")
                print(f"outbox 版本目录：{result['outbox_version']}")
                print(f"manifest：{result['manifest']}")
                for item in result["files"]:
                    print(f"  {item['path']}  {item['size']} bytes  sha256={item['sha256'][:12]}…")
        elif command == "hello":
            result = ws.cmd_hello()
            if args.json:
                _print_json(result)
            else:
                print(f"心跳已更新：{result['guid']} state={result['state']} last_seen={result['last_seen']}")
        elif command == "task":
            result = ws.cmd_task_create(
                assignee=args.assignee,
                title=args.title,
                inputs=args.inputs,
                outputs=args.outputs,
                acceptance=args.acceptance,
                depends_on=args.depends_on,
                priority=args.priority,
                body=args.body,
                task_id=args.task_id,
            )
            if args.json:
                _print_json(result)
            else:
                print(f"已创建任务卡：{result['task']['id']} — {result['task']['title']}")
                print(f"指派给：{result['task']['assignee']}  状态：{result['task']['status']}")
        elif command == "lint-tasks":
            result = ws.lint_tasks_file(file_path=args.file_path)
            if args.json:
                _print_json(result)
            else:
                if result["ok"]:
                    print(f"OK：{len(result['tasks'])} 个任务卡通过校验")
                else:
                    print(f"FAIL：发现 {len(result['errors'])} 个问题")
                    for error in result["errors"]:
                        print(f"  - {error}")
            if not result["ok"]:
                return 1
        elif command == "approve":
            result = ws.approve_agent(
                args.install, args.install_token, args.guid, args.role
            )
            agent = result["agent"]
            if args.json:
                _print_json({"agent": agent, "workspace": result["workspace"]})
            else:
                print(f"已核准：{agent['guid']} / {agent['name']} / {agent['role']} / active")
                print(f"outbox 路径：agents/{agent['guid']}/outbox/")
                print("现在让 Agent 运行：desk whoami && desk doctor")
                print("注意：程序不分配或修改飞书权限；各 Agent 的读写边界靠 INSTALL.md 协议与角色约束。")
        elif command == "pending":
            results = ws.pending_registrations(args.install, args.install_token)
            if args.json:
                _print_json({"registrations": results})
            else:
                if not results:
                    print("join/ 里没有注册申请。")
                else:
                    for item in results:
                        print(
                            f"{item.get('guid', '?'):10} {item.get('state', '?'):8} "
                            f"{item.get('role', '?'):6} {item.get('name', '?'):20} "
                            f"{item.get('feishu_open_id', '')}"
                        )
        elif command == "put":
            dest = ws.put_shared_file(args.install, args.install_token, args.local_file, args.dest)
            print(f"已上传：{args.local_file} -> {dest}")
        else:  # pragma: no cover
            parser.error(f"未知命令：{command}")
    except DeskError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())