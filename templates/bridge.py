"""Read a conductor's project requests and return durable results."""
import html
import json
import os
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import runner


def choose_routes(root, old, allowed, changes, manual_connected, connection_updates, debugger_cli):
    prior_routes = old.get("routes", {})
    routes = {}
    for role in allowed:
        prior = prior_routes.get(role)
        if role == "debugger" and debugger_cli:
            if changes.get(role) in ("codex", "auto"):
                raise ValueError("기존 Claude 디버거는 Codex 역할로 동시에 지정할 수 없습니다.")
            routes[role] = changes.get(role, "manual")
        elif role in changes:
            routes[role] = changes[role]
        elif role in manual_connected:
            routes[role] = prior if prior in ("external", "web") else "manual"
        else:
            routes[role] = prior or ("manual" if role == "conductor" else "external")

    automatic = [role for role, route in routes.items() if route == "auto"]
    if not automatic:
        return routes
    for role in automatic:
        app = connection_updates.get(role, {}).get("app")
        if app and app.casefold() != "codex":
            raise ValueError(f"{app}로 직접 보낼 자동 연결이 없습니다. 서비스 유지와 실행기 선택을 확인하세요.")
    try:
        runner.codex_subscription(root)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError(f"자동 실행에 필요한 Codex CLI를 확인하지 못했습니다. {exc}") from None
    for role in automatic:
        routes[role] = "codex"
    return routes


def configuration_result(root, flow, config, refreshed=(), warnings=()):
    allowed = flow.installed_roles(config)
    missing = flow.missing_required_roles(root, config, allowed)
    setup = flow.load_setup(root, config) or {}
    registration_ids = setup.get("registration_ids", {})
    role = next((role for role in missing if role in registration_ids), None)
    return {"status": "CONFIGURED", "roles": config["roles"], "routes": config.get("routes", {}),
            "role_profiles": config.get("role_profiles", {}),
            "pending_manual": missing, "pending_web": missing, "pending_automatic": [],
            "next_registration": flow.role_registration(root, config, role, registration_ids[role]) if role else None,
            "refreshed_roles": list(refreshed), "refresh_warnings": list(warnings),
            "overview": flow.role_overview(root, config)}


def read_registrations(root, flow, config, registration_ids):
    assignments, connections, warnings = {}, {}, []
    for role, identifier in registration_ids.items():
        path = flow.registration_path(root, role, identifier)
        try:
            if path.is_symlink() or path.parent.is_symlink() or not path.resolve().is_relative_to(root):
                raise ValueError("프로젝트 내부의 등록 기록만 사용할 수 있습니다.")
            if not path.exists():
                continue
            record = flow.load_json(path)
            if record.get("role") != role or record.get("registration_id") != identifier:
                raise ValueError("현재 역할 등록 번호와 다릅니다.")
            detail = record.get("connection")
            if isinstance(detail, dict):
                detail = {
                    key: value.strip() if isinstance(value, str) else value
                    for key, value in detail.items()
                    if value is not None and (not isinstance(value, str) or value.strip())
                }
            flow.validate_connections({role: detail}, [role])
        except (OSError, ValueError):
            warnings.append(f"{flow.role_label(role, config)} 등록 기록을 읽지 못했습니다. 해당 채팅에서 등록 문구를 다시 실행해 주세요.")
            continue
        app, session = detail.get("app"), detail.get("session")
        assignments[role] = " · ".join(part for part in (app, session) if part) if session else (
            f"연결한 {flow.role_label(role, config)} 채팅"
        )
        connections[role] = detail
    return assignments, connections, warnings


def refresh_roles(root, flow):
    try:
        return configure(root, flow, {}, refresh=True)
    except runner.LockBusy:
        return configuration_result(root, flow, flow.load_config(root), warnings=(
            "실행 중인 요청이 있어 저장된 역할 목록을 표시합니다. 요청이 끝난 뒤 다시 조회하세요.",
        ))


def configure(root, flow, request, *, refresh=False):
    control = root / flow.CONTROL
    with runner.project_lock(root, flow.CONTROL / "runner.lock"):
        old = flow.load_config(root)
        state = flow.load_state(root, old)
        previous_setup = flow.load_setup(root, old) or {}
        registration_ids = previous_setup.get("registration_ids", {})
        refreshed, warnings = {}, []
        if refresh:
            if previous_setup.get("status") != "PENDING" or not previous_setup["role_order_confirmed"]:
                return configuration_result(root, flow, old)
            refreshed, connections, warnings = read_registrations(root, flow, old, registration_ids)
            waiting = set(flow.missing_required_roles(root, old, flow.installed_roles(old))) - {"conductor"}
            if not refreshed and waiting.issubset(registration_ids):
                return configuration_result(root, flow, old, warnings=warnings)
            request = {"manual_connected": refreshed, "agent_connections": connections}
        definitions = request.get("custom_roles", {})
        if not isinstance(definitions, dict):
            raise ValueError("새 역할은 ID, 표시 이름과 작업 지침으로 정의하세요.")
        candidate = dict(old, custom_roles={**old.get("custom_roles", {}), **definitions})
        catalog = flow.role_catalog(candidate)
        profile_updates = request.get("role_profiles", {})
        if not isinstance(profile_updates, dict) or any(
            role not in catalog or (persona is not None and not isinstance(persona, str))
            for role, persona in profile_updates.items()
        ):
            raise ValueError("role_profiles에는 역할 ID와 성격·임무 문자열을 지정하세요.")
        profiles = dict(old.get("role_profiles", {}))
        for role, persona in profile_updates.items():
            if persona is None or not persona.strip():
                profiles.pop(role, None)
            else:
                profiles[role] = persona.strip()
        candidate = dict(candidate, role_profiles=profiles)
        if (definitions or profile_updates) and not any(key in request for key in (
            "roles", "routes", "manual_connected", "web_connected", "agent_connections", "project_type",
        )):
            path = control / "config.json"
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                raise ValueError("설정 파일이 프로젝트 안에 있는지 확인하세요.")
            runner.write_json(path, candidate)
            return {"status": "DEFINED", "role_profiles": profiles, "overview": flow.role_overview(root, candidate)}
        roles = request.get("roles", old["roles"])
        flow.validate_roles(roles, None, candidate)
        failure = old.get("on_failure") if "verifier" in roles and "debugger" not in roles else None
        allowed = [*roles, failure] if failure else roles
        project_type = request.get("project_type", old["project_type"])
        if project_type not in flow.PROJECT_TYPES:
            raise ValueError("지원되는 프로젝트 유형을 지정하세요.")
        if state["status"] in ("ACTIVE", "BLOCKED"):
            current = state["active_role"]
            if project_type != old["project_type"] or current not in allowed or (
                state["resume_role"] and state["resume_role"] not in allowed
            ):
                raise ValueError("현재 작업의 담당·복귀 역할과 작업 유형은 이 단계가 끝난 뒤 바꿀 수 있습니다.")
            anchor = current if current in old["roles"] else state["resume_role"]
            if anchor and (
                anchor not in old["roles"] or anchor not in roles
                or old["roles"][:old["roles"].index(anchor) + 1] != roles[:roles.index(anchor) + 1]
            ):
                raise ValueError("현재 단계까지의 역할 순서를 유지하고 다음 단계부터 변경해 주세요.")
        changes = request.get("routes", {})
        manual_connected = request.get("manual_connected", request.get("web_connected", {}))
        connection_updates = request.get("agent_connections", {})
        flow.validate_connections(connection_updates, allowed)
        if not isinstance(changes, dict) or any(role not in allowed or route not in (*flow.ROUTES, "auto")
                                                for role, route in changes.items()):
            raise ValueError("실행 방식에는 선택된 역할과 thread, auto, manual, codex 또는 external을 지정하세요.")
        if changes.get("conductor") in ("auto", "codex"):
            raise ValueError("PM은 현재 채팅에서 역할 설정과 작업 인계를 맡습니다.")
        if not isinstance(manual_connected, dict) or any(
            role not in allowed or not isinstance(value, str) or not value.strip()
            for role, value in manual_connected.items()
        ):
            raise ValueError("연결 확인에는 선택된 역할과 채팅 표시 이름을 지정하세요.")
        previous = flow.load_assignments(root, old)
        debugger_cli = old.get("debugger_cli") if failure else None
        routes = choose_routes(root, old, allowed, changes, manual_connected, connection_updates, debugger_cli)
        confirmed = set(previous_setup["confirmed_roles"]) if previous_setup else set(previous)
        assignments = {}
        saved_connections = old.get("agent_connections", {})
        fallbacks = {role: saved for role, saved in old.get("manual_fallbacks", {}).items() if role in allowed}
        connections = {}
        for role in allowed:
            previous_connection = saved_connections.get(role, {})
            was_local = flow.local_role(old, role)
            is_local = routes[role] == "codex"
            is_thread = routes[role] == "thread"
            reconnect_external = (
                changes.get(role) == "external" and role not in manual_connected and role != "conductor"
                and not (role == "debugger" and debugger_cli)
            )
            restore_manual = (was_local and routes[role] == "manual" and role in fallbacks
                              and role not in manual_connected)
            change = connection_updates.get(role, {})
            if is_local and not was_local and role in confirmed and role in previous:
                fallbacks[role] = {"assignment": previous[role], "connection": previous_connection}
            if role == "debugger" and debugger_cli:
                assignments[role] = "Claude CLI"
            elif is_local:
                assignments[role] = "Codex CLI"
            elif is_thread:
                assignments[role] = "Antigravity Thread"
            elif role in manual_connected:
                assignments[role] = manual_connected[role]
            elif restore_manual:
                assignments[role] = fallbacks[role]["assignment"]
                previous_connection = fallbacks[role].get("connection", {})
            elif role in confirmed and role in previous and not was_local and not reconnect_external:
                assignments[role] = previous[role]
            if (role in manual_connected and manual_connected[role] != previous.get(role)
                    or (is_local and not was_local)
                    or (was_local and not is_local and not restore_manual)
                    or reconnect_external
                    or ("app" in change and previous_connection.get("app", change["app"]) != change["app"])):
                previous_connection = {}
            detail = {**previous_connection, **change}
            if detail:
                connections[role] = detail
        missing = [role for role in allowed if role not in assignments]
        config = dict(candidate, project_type=project_type, roles=roles, routes=routes,
                      on_failure=failure, debugger_cli=debugger_cli, agent_connections=connections,
                      manual_fallbacks=fallbacks)
        state = dict(state, project_type=project_type)
        flow.validate_state(state, config)
        invitations = {}
        for role in missing:
            if role != "conductor":
                force_new = changes.get(role) == "external" and role not in manual_connected
                saved = registration_ids.get(role) if (
                    routes[role] == old.get("routes", {}).get(role) and not force_new
                ) else None
                invitations[role] = saved or uuid.uuid4().hex
        if invitations:
            inbox = root / flow.REGISTRATIONS
            if inbox.is_symlink() or not inbox.resolve().is_relative_to(root):
                raise ValueError("등록 기록을 저장할 폴더가 프로젝트 안에 있는지 확인하세요.")
            inbox.mkdir(exist_ok=True)
        setup = dict(previous_setup, status="PENDING" if missing else "READY",
                     role_order_confirmed=True, confirmed_roles=[role for role in allowed if role in assignments],
                     registration_ids=invitations)
        # The caller uses the request result only after all files have been written.
        updates = {"config.json": config, "assignments.json": assignments, "setup.json": setup}
        if state["project_type"] != old["project_type"]:
            updates["state.json"] = state
        originals = {}
        for name in updates:
            path = control / name
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                raise ValueError(f"설정 파일이 프로젝트 안에 있는지 확인하세요: {name}")
            originals[name] = flow.load_json(path) if path.exists() else None
        written = []
        try:
            for name, data in updates.items():
                if originals[name] != data:
                    runner.write_json(control / name, data)
                    written.append(name)
        except (OSError, KeyboardInterrupt):
            for name in reversed(written):
                if originals[name] is None:
                    (control / name).unlink(missing_ok=True)
                else:
                    runner.write_json(control / name, originals[name])
            raise
        return configuration_result(root, flow, config, refreshed=refreshed, warnings=warnings)


def load_receipt(root, flow):
    path = root / flow.CONTROL / "dispatch_result.json"
    return flow.load_json(path) if path.is_file() else {}


def dispatch(root, flow):
    try:
        return process_request(root, flow)
    except runner.LockBusy:
        request = flow.load_json(root / flow.CONTROL / "dispatch.json")
        receipt = load_receipt(root, flow)
        return receipt if receipt.get("id") == request.get("id") else {
            "id": request.get("id"), "status": "QUEUED",
        }


def process_request(root, flow):
    root = Path(root).resolve()
    control = root / flow.CONTROL
    path = control / "dispatch.json"
    if not path.is_file():
        return None
    with runner.project_lock(root, flow.CONTROL / "dispatch.lock"):
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("연결 요청 파일은 프로젝트 안에 있어야 합니다.")
        request = flow.load_json(path)
        request_id = request.get("id")
        if not isinstance(request_id, str) or not request_id or len(request_id) > 100:
            raise ValueError("dispatch.json에 고유한 요청 id가 필요합니다.")
        receipt_path = control / "dispatch_result.json"
        receipt = load_receipt(root, flow)
        if receipt.get("id") == request_id:
            if receipt.get("status") == "RUNNING":
                receipt = dict(receipt, status="ERROR", message="이전 실행이 중단됐습니다. 상태를 확인한 뒤 새 요청 id로 재개하세요.")
                runner.write_json(receipt_path, receipt)
            return receipt
        runner.write_json(receipt_path, {"id": request_id, "status": "RUNNING"})
        try:
            if request.get("action") == "configure":
                result = configure(root, flow, request)
            elif request.get("action") == "roles":
                result = refresh_roles(root, flow)
            elif request.get("action") == "temporary":
                result = runner.run_temporary_role(root, flow, request)
            elif request.get("action") == "manual_prompt":
                config = flow.load_config(root)
                role = request.get("role")
                prompt = flow.one_off_prompt(root, config, role, request.get("task"), request.get("instructions"))
                announcement = f"선택하신 {flow.role_label(role, config)} 채팅에 일을 넘기겠습니다."
                result = {"status": "MANUAL_PROMPT", "role": role, "announcement": announcement, "prompt": prompt}
            elif request.get("action") == "run":
                config = flow.load_config(root)
                state = flow.load_state(root, config)
                if not state["current_task"].strip() or state["current_task"] != request.get("task") or (
                    state["active_role"] != request.get("role") or state["status"] != "ACTIVE"
                ):
                    raise ValueError("인계 요청과 현재 작업·담당 역할이 일치하지 않습니다.")
                missing = flow.missing_required_roles(root, config, request.get("required_roles", []))
                if missing:
                    result = {"status": "NEEDS_DECISION", "missing_roles": missing,
                              "guide": flow.missing_owner_choice(config, missing)}
                else:
                    runner.run_roles(root, flow)
                    state = flow.load_state(root, config)
                    result = {"status": {"DONE": "DONE", "BLOCKED": "BLOCKED"}.get(state["status"], "WAITING"),
                              "role": state["active_role"], "guide": flow.handoff_guide(root, config, state),
                              "handoff": "docs/handoff.md", "reviews": ".ai_orchestrator/reviews.jsonl"}
            else:
                raise ValueError("지원되는 연결 요청은 configure, roles, run, temporary, manual_prompt입니다.")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            result = {"status": "ERROR", "message": str(exc)}
        receipt = {"id": request_id, **result}
        runner.write_json(receipt_path, receipt)
        return receipt


def close_requested(path, flow, session):
    if not path.is_file() or path.is_symlink():
        return None
    try:
        upgrade = flow.load_json(path)
    except (OSError, ValueError):
        return None
    valid_until = upgrade.get("valid_until")
    if (upgrade.get("session") == session and type(valid_until) in (float, int)
            and time.time() <= valid_until):
        return "stop" if upgrade.get("reason") == "stop" else "update"
    return None


DASHBOARD_HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>OC Kit 진행 대시보드</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --muted:#94a3b8; --text:#f8fafc; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; --err:#ef4444; --border:#334155; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; background:var(--bg); color:var(--text); line-height:1.5; }
  .wrap { max-width:1080px; margin:0 auto; padding:24px 18px 48px; }
  header { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; margin-bottom:20px; }
  h1 { font-size:20px; margin:0; }
  .badge { display:inline-block; padding:4px 10px; border-radius:999px; font-size:12px; font-weight:700; background:#334155; }
  .badge.ACTIVE { background:rgba(56,189,248,.2); color:var(--accent); }
  .badge.DONE { background:rgba(34,197,94,.2); color:var(--ok); }
  .badge.BLOCKED { background:rgba(239,68,68,.2); color:var(--err); }
  .meta { color:var(--muted); font-size:13px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(240px,1fr)); gap:12px; margin:16px 0 24px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px; }
  .card.active { border-color:var(--accent); box-shadow:0 0 0 1px rgba(56,189,248,.35); }
  .card.done { border-color:rgba(34,197,94,.4); }
  .card.blocked { border-color:var(--err); }
  .role-title { font-weight:700; font-size:15px; display:flex; justify-content:space-between; gap:8px; }
  .role-sub { font-size:12px; color:var(--muted); margin-top:4px; }
  .persona { margin-top:8px; font-size:12px; color:#cbd5e1; background:#0f172a; padding:8px; border-radius:8px; white-space:pre-wrap; }
  .box { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; margin-bottom:18px; }
  .box h2 { margin:0 0 10px; font-size:15px; color:var(--accent); }
  pre { margin:0; white-space:pre-wrap; word-break:break-word; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12.5px; color:#e2e8f0; }
  button { background:var(--accent); color:#0f172a; border:0; border-radius:8px; padding:6px 12px; font-weight:700; cursor:pointer; font-size:12px; }
  .row { display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:8px; }
  .review { border-top:1px solid var(--border); padding:8px 0; font-size:13px; }
  .review:first-child { border-top:0; padding-top:0; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>OC Kit 진행 대시보드</h1>
      <div class="meta" id="projectMeta">불러오는 중...</div>
    </div>
    <span class="badge" id="statusBadge">-</span>
  </header>
  <div class="box">
    <h2>현재 작업</h2>
    <div id="currentTask" style="font-size:14px;">-</div>
  </div>
  <div class="box" id="webBox" style="display:none;">
    <div class="row">
      <h2 style="margin:0;">웹 채팅 전달 문구 (MCP)</h2>
      <button id="copyBtn" onclick="copyWeb()">복사</button>
    </div>
    <pre id="webInstruction"></pre>
  </div>
  <h2 style="font-size:15px; margin:0 0 8px;">역할 파이프라인</h2>
  <div class="grid" id="rolesGrid"></div>
  <div class="box">
    <h2>작업 · 대화 타임라인 (docs/handoff.md)</h2>
    <pre id="handoffText">-</pre>
  </div>
  <div class="box">
    <h2>최근 검수 내역 (reviews.jsonl)</h2>
    <div id="reviewsList" class="meta">기록 없음</div>
  </div>
</div>
<script>
let lastWeb = "";
function copyWeb() {
  if (!lastWeb) return;
  navigator.clipboard.writeText(lastWeb).then(() => {
    const b = document.getElementById("copyBtn");
    b.textContent = "복사됨";
    setTimeout(() => b.textContent = "복사", 1500);
  });
}
function esc(s) { return String(s || "").replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])); }
async function refresh() {
  try {
    const res = await fetch("/api/state", {cache:"no-store"});
    if (!res.ok) return;
    const d = await res.json();
    document.getElementById("projectMeta").textContent = `${d.project_root} · ${d.project_type_label} · 갱신 ${new Date().toLocaleTimeString()}`;
    const sb = document.getElementById("statusBadge");
    sb.textContent = d.state.status;
    sb.className = "badge " + d.state.status;
    document.getElementById("currentTask").textContent = d.state.current_task || "대기 중 (지휘자 채팅에서 작업을 요청하세요)";
    const wb = document.getElementById("webBox");
    if (d.web_instruction) {
      lastWeb = d.web_instruction;
      document.getElementById("webInstruction").textContent = d.web_instruction;
      wb.style.display = "block";
    } else {
      lastWeb = "";
      wb.style.display = "none";
    }
    document.getElementById("rolesGrid").innerHTML = d.roles.map(r => `
      <div class="card ${r.phase}">
        <div class="role-title"><span>${esc(r.label)}</span><span class="badge ${r.phase.toUpperCase()}">${esc(r.phase_label)}</span></div>
        <div class="role-sub">${esc(r.app || "환경 미정")} · ${esc(r.model || "모델 기본")}</div>
        <div class="role-sub">${esc(r.handoff)}</div>
        ${r.persona ? `<div class="persona">${esc(r.persona)}</div>` : ""}
      </div>
    `).join("");
    document.getElementById("handoffText").textContent = d.handoff || "아직 기록이 없습니다.";
    const rl = document.getElementById("reviewsList");
    rl.innerHTML = d.reviews.length ? d.reviews.map(rv => `
      <div class="review"><strong>[${esc(rv.role)}] ${rv.approved ? "승인" : "보완 필요"}</strong> — ${esc(rv.summary)}</div>
    `).join("") : "기록 없음";
  } catch (e) {}
}
refresh();
setInterval(refresh, 2000);
</script>
</body>
</html>
"""


def dashboard_payload(root, flow):
    config = flow.load_config(root)
    state = flow.load_state(root, config)
    assignments = flow.load_assignments(root, config)
    profiles = config.get("role_profiles", {})
    installed = flow.installed_roles(config)
    active_role = state.get("active_role")
    active_idx = installed.index(active_role) if active_role in installed else -1
    roles = []
    for idx, role in enumerate(installed):
        detail = flow.connection_details(config, role, assignments.get(role, ""))
        if state["status"] == "DONE":
            phase, phase_label = "done", "완료"
        elif state["status"] == "BLOCKED" and role == active_role:
            phase, phase_label = "blocked", "중단"
        elif state["status"] == "ACTIVE" and role == active_role:
            phase, phase_label = "active", "진행 중"
        elif state["status"] == "ACTIVE" and active_idx > idx:
            phase, phase_label = "done", "완료"
        else:
            phase, phase_label = "pending", "대기"
        roles.append({
            "id": role,
            "label": flow.role_label(role, config),
            "app": detail["app"],
            "model": detail["model"],
            "handoff": detail["handoff"],
            "persona": profiles.get(role, ""),
            "phase": phase,
            "phase_label": phase_label,
        })
    handoff_path = root / "docs/handoff.md"
    handoff = handoff_path.read_text(encoding="utf-8") if handoff_path.is_file() else ""
    reviews_path = root / flow.CONTROL / "reviews.jsonl"
    reviews = []
    if reviews_path.is_file():
        for line in reviews_path.read_text(encoding="utf-8").splitlines()[-20:]:
            try:
                reviews.append(json.loads(line))
            except ValueError:
                continue
    web_instruction = ""
    if state["status"] == "ACTIVE" and active_role and config.get("routes", {}).get(active_role) in ("manual", "external", "web"):
        web_instruction = flow.web_short_instruction(root, config, state, active_role)
    return {
        "project_root": str(root),
        "project_type": config["project_type"],
        "project_type_label": flow.PROJECT_TYPES[config["project_type"]].label,
        "state": state,
        "roles": roles,
        "handoff": handoff,
        "reviews": list(reversed(reviews)),
        "web_instruction": web_instruction,
    }


def start_dashboard_server(root, flow):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/" or self.path.startswith("/index.html"):
                body = DASHBOARD_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/api/state"):
                try:
                    body = json.dumps(dashboard_payload(root, flow), ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                except (OSError, ValueError) as exc:
                    body = json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
                    self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


def listen(root, flow):
    root = Path(root).resolve()
    marker = root / flow.CONTROL / "bridge.json"
    upgrade_request = root / flow.CONTROL / "upgrade_request.json"
    session = uuid.uuid4().hex
    with runner.project_lock(root, flow.CONTROL / "bridge.lock"):
        server, port = start_dashboard_server(root, flow)
        dashboard_url = f"http://127.0.0.1:{port}"
        print(f"로컬 연결이 시작됐습니다. 대시보드: {dashboard_url}", flush=True)
        started_at = time.time()
        handled = load_receipt(root, flow).get("id")
        last_error = None
        try:
            while True:
                runner.write_json(marker, {"status": "READY", "updated_at": time.time(),
                                           "session": session, "upgrade_protocol": 1,
                                           "pid": os.getpid(), "started_at": started_at,
                                           "dashboard_url": dashboard_url})
                closing = close_requested(upgrade_request, flow, session)
                if closing:
                    reason = "종료 요청을 받아" if closing == "stop" else "업데이트를 위해"
                    print(f"{reason} 대기 연결을 닫습니다.", flush=True)
                    return
                try:
                    receipt = process_request(root, flow)
                    last_error = None
                    if receipt and receipt["id"] != handled:
                        print(f"PM 요청 결과 · {receipt['status']}", flush=True)
                        handled = receipt["id"]
                except runner.LockBusy:
                    pass
                except (OSError, ValueError) as exc:
                    # A direct shell dispatch may still be writing the file; log repeated errors once.
                    message = str(exc)
                    if message == last_error:
                        print(f"PM 요청 처리 오류: {message}", flush=True)
                        last_error = "__logged__"
                    elif last_error != "__logged__":
                        last_error = message
                time.sleep(2)
        finally:
            server.shutdown()
            server.server_close()
            runner.write_json(marker, {"status": "OFFLINE"})
