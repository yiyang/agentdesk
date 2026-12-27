#!/usr/bin/env bash
# Local offline demo for agentdesk v0.1 — no Feishu credentials needed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

WS="$TMP/workspace"
H_WORKER="$TMP/home-worker"
H_MASTER="$TMP/home-master"

desk() {
  PYTHONPATH="$ROOT" python3 -m agentdesk "$@"
}
desk_env() {
  local home="$1"; shift
  local open_id="$1"; shift
  AGENTDESK_HOME="$home" AGENTDESK_LOCAL_OPEN_ID="$open_id" PYTHONPATH="$ROOT" python3 -m agentdesk "$@"
}

echo "== 1. 初始化本地工作区：执行初始化的 Agent 自动成为 active master =="
desk_env "$H_MASTER" ou_demo_master init --backend local --root "$WS" --project "演示项目" --summary "本地离线演示" --name "demo-master"
M_GUID="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['agents'] and json.load(open(sys.argv[1]))['master_guid'])" "$WS/_control/agents.json")"
echo "master GUID: $M_GUID"
desk_env "$H_MASTER" ou_demo_master whoami
desk_env "$H_MASTER" ou_demo_master doctor

echo
echo "== 2. worker 上报身份，由初始化 Agent（master）核准 =="
desk_env "$H_WORKER" ou_demo_worker enroll --install "$WS/INSTALL.md" --name "demo-worker" --role worker --json > "$TMP/worker.json"
W_GUID="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['registration']['guid'])" "$TMP/worker.json")"
echo "worker GUID: $W_GUID"
desk_env "$H_MASTER" ou_demo_master approve "$W_GUID" --role worker --install "$WS/INSTALL.md"
desk_env "$H_WORKER" ou_demo_worker whoami
desk_env "$H_WORKER" ou_demo_worker doctor

echo
echo "== 3. 放输入，master 建任务卡 =="
printf '示例输入：十一月三笔订单，总额 1200 元。\n' > "$TMP/brief.md"
desk_env "$H_MASTER" ou_demo_master put "$TMP/brief.md" shared/brief.md --install "$WS/INSTALL.md"
desk_env "$H_MASTER" ou_demo_master task create \
  --assignee "$W_GUID" \
  --title "整理演示简报" \
  --input shared/brief.md \
  --output out/summary.md \
  --acceptance "包含总额数字" \
  --acceptance "注明来源 shared/brief.md" \
  --priority P1 \
  --json > "$TMP/task.json"
TASK_ID="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['task']['id'])" "$TMP/task.json")"
echo "task: $TASK_ID"
desk_env "$H_MASTER" ou_demo_master lint-tasks

echo
echo "== 4. worker 接活：tasks -> pull -> 写 out/ -> push =="
desk_env "$H_WORKER" ou_demo_worker tasks --mine
desk_env "$H_WORKER" ou_demo_worker pull "$TASK_ID"
OUT="$H_WORKER/work/tasks/$TASK_ID/out/summary.md"
printf '# 演示简报\n\n- 来源：shared/brief.md\n- 订单笔数：3\n- 总额：1200 元\n' > "$OUT"
desk_env "$H_WORKER" ou_demo_worker push "$TASK_ID" --note "本地演示第一版"
echo
echo "== 5. outbox 里可以看到版本化交付与 manifest =="
find "$WS/agents/$W_GUID/outbox" -type f | sort
echo "--- manifest ---"
cat "$WS/agents/$W_GUID/outbox/$TASK_ID/manifest.json"

echo
echo "演示完成。工作区在本次运行结束后自动清理（$TMP）。"