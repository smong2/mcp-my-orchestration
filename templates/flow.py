#!/usr/bin/env python3
"""Inspect project handoffs or start the local role runner."""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

CONTROL = Path(".ai_orchestrator")
CONDUCTOR_START = CONTROL / "CONDUCTOR_START.md"
REGISTRATIONS = CONTROL / "registrations"
ROLES = {
    "conductor": "PM",
    "planner": "기획자 - Planner",
    "designer": "디자이너 - UI/UX",
    "architect": "아키텍트 - SA",
    "developer": "개발자 - Dev",
    "verifier": "검증자 - QA",
    "debugger": "디버거 - Debug",
}
ROUTES = ("thread", "manual", "codex", "external", "web")  # "web" is the legacy external channel.
KNOWN_APPS = ("Antigravity", "Codex", "Gemini", "Claude", "ChatGPT")
APP_DISPLAY_NAMES = {"antigravity": "안티그래비티"}

class ProjectType(NamedTuple):
    label: str
    checks: str
    tools: tuple[str, ...] = ()


PROJECT_TYPES = {
    "general": ProjectType("일반 · 미정", "합의한 산출물과 완료 조건을 확인한다."),
    "web": ProjectType(
        "웹 앱 · 프런트엔드 (npm)",
        "프로젝트 루트에서 `npm run lint`와 `npm run build`를 실행한다. 필요한 화면과 사용자 흐름도 확인한다.",
        ("node", "npm"),
    ),
    "flutter": ProjectType(
        "Flutter 앱",
        "프로젝트 루트에서 `flutter analyze`와 `flutter test`를 실행한다. 대상 기기에서 필요한 동작도 확인한다.",
        ("flutter",),
    ),
    "static-web": ProjectType(
        "정적 웹사이트 · 랜딩 페이지",
        "브라우저에서 링크·리소스·반응형 레이아웃을 확인한다. 생성기가 있으면 프로젝트에 정의된 빌드도 실행한다.",
    ),
    "backend": ProjectType(
        "백엔드 · API",
        "프로젝트가 사용하는 테스트와 API 계약을 확인한다. 정상·오류 응답과 인증·데이터 변경을 요구사항에 맞춰 점검한다.",
    ),
    "ios": ProjectType(
        "iOS 네이티브 앱",
        "프로젝트에서 쓰는 Xcode 스킴의 빌드와 테스트를 확인한다. 기기에서만 확인할 동작은 별도로 기록한다.",
        ("xcodebuild",),
    ),
    "android": ProjectType(
        "Android 네이티브 앱",
        "프로젝트의 Gradle 모듈과 빌드 변형을 확인하고 해당 빌드·테스트 태스크를 실행한다.",
    ),
    "game": ProjectType(
        "게임 · 게임 엔진 프로젝트",
        "사용할 엔진과 대상 플랫폼을 확인하고 프로젝트의 실행·테스트 절차를 따른다. 게임 진행과 입력·재시작을 점검한다.",
    ),
    "automation": ProjectType(
        "자동화 · CLI 도구",
        "대표 입력과 잘못된 입력, 출력, 종료 코드, 반복 실행 시 동작을 확인한다.",
    ),
    "docs": ProjectType(
        "기획 · 문서",
        "목적과 독자, 요구사항, 출처, 누락된 결정, 합의한 문서 형식과 완료 조건을 확인한다.",
    ),
    "design": ProjectType(
        "디자인 · 시안",
        "합의한 화면과 상태, 사용자 흐름, 표시 크기·접근성, 전달 형식을 확인한다.",
    ),
    "architecture": ProjectType(
        "아키텍처 · 기술 설계",
        "요구사항과 구조의 대응, 인터페이스, 데이터 흐름, 선택 이유, 구현 순서와 검증 방법을 확인한다.",
    ),
}
STATUSES = ("IDLE", "ACTIVE", "BLOCKED", "DONE")


def load_json(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}은 JSON 객체여야 합니다.")
    return data


def role_catalog(config):
    custom = config.get("custom_roles", {})
    if not isinstance(custom, dict):
        raise ValueError("custom_roles에는 역할 ID와 정의를 지정하세요.")
    available = dict(ROLES)
    for role, definition in custom.items():
        if (not isinstance(role, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", role)
                or role in ROLES or role in ("next", "merge", "setup_conductor")):
            raise ValueError(f"사용자 역할 ID를 확인하세요: {role}")
        if not isinstance(definition, dict) or any(
            not isinstance(definition.get(field), str) or not definition[field].strip()
            for field in ("label", "instructions")
        ):
            raise ValueError(f"사용자 역할 {role}에는 표시 이름과 작업 지침이 필요합니다.")
        label = definition["label"].strip()
        if len(label.splitlines()) != 1:
            raise ValueError(f"사용자 역할 {role}의 표시 이름을 한 줄로 적으세요.")
        available[role] = label
    return available


def validate_roles(roles, on_failure, config=None):
    available = role_catalog(config or {})
    if not isinstance(roles, list) or not roles or any(
        not isinstance(role, str) or role not in available for role in roles
    ):
        raise ValueError("전체 역할 목록에 있는 역할 ID를 선택하세요.")
    if len(set(roles)) != len(roles):
        raise ValueError("같은 역할을 한 작업에 두 번 배치할 수 없습니다.")
    if "conductor" in roles and roles[0] != "conductor":
        raise ValueError("PM을 선택하면 첫 역할로 배치하세요.")
    if on_failure not in (None, "debugger") or (
        on_failure == "debugger" and ("verifier" not in roles or "debugger" in roles)
    ):
        raise ValueError("오류 인계용 디버거는 검증자가 있는 흐름에 별도로 추가하세요.")


def load_config(root):
    config = load_json(root / CONTROL / "config.json")
    if config.get("schema_version") != 2:
        raise ValueError("이 프로젝트는 이전 설정을 사용합니다. 기존 도우미를 쓰거나 별도 폴더에서 새 역할 설정을 시작하세요.")
    if config.get("project_root") != str(root.resolve()):
        raise ValueError("프로젝트 경로가 설치 당시와 다릅니다. 이동과 경로 변경을 확인하세요.")
    if config.get("project_type") not in PROJECT_TYPES:
        raise ValueError("지원하는 작업 유형을 선택하세요: " + ", ".join(PROJECT_TYPES))
    validate_roles(config.get("roles"), config.get("on_failure"), config)
    routes = config.get("routes", {})
    if not isinstance(routes, dict) or any(
        role not in installed_roles(config) or route not in ROUTES
        for role, route in routes.items()
    ):
        raise ValueError("config.json의 routes에는 선택된 역할과 manual, codex 또는 external을 지정하세요.")
    if config.get("debugger_cli") not in (None, "claude") or (
        config.get("debugger_cli") and config.get("on_failure") != "debugger"
    ):
        raise ValueError("디버거 CLI를 지정하려면 오류 인계용 디버거가 필요합니다.")
    if config.get("debugger_cli") == "claude" and routes.get("debugger") == "codex":
        raise ValueError("디버거에 Codex와 Claude를 동시에 배정할 수 없습니다.")
    validate_connections(config.get("agent_connections", {}), installed_roles(config))
    profiles = config.get("role_profiles", {})
    if not isinstance(profiles, dict) or any(
        role not in role_catalog(config) or not isinstance(persona, str) or not persona.strip()
        for role, persona in profiles.items()
    ):
        raise ValueError("role_profiles에는 설치된 역할 ID와 비어 있지 않은 임무·성격 설명을 지정하세요.")
    fallbacks = config.get("manual_fallbacks", {})
    if not isinstance(fallbacks, dict) or any(
        role not in installed_roles(config) or not isinstance(saved, dict)
        or not isinstance(saved.get("assignment"), str) or not saved["assignment"].strip()
        for role, saved in fallbacks.items()
    ):
        raise ValueError("수동으로 돌아갈 채팅의 저장 정보를 확인하세요.")
    validate_connections({role: saved.get("connection", {}) for role, saved in fallbacks.items()},
                         installed_roles(config))
    return config


def installed_roles(config):
    roles = config["roles"]
    return [*roles, config["on_failure"]] if config.get("on_failure") else roles


def local_role(config, role):
    return config.get("routes", {}).get(role) == "codex"


def validate_connections(connections, allowed):
    fields = {"app", "session", "model"}
    if not isinstance(connections, dict) or any(
        role not in allowed or not isinstance(detail, dict) or not set(detail).issubset(fields)
        or any(not isinstance(value, str) or not value.strip() or len(value.splitlines()) != 1
               for value in detail.values())
        for role, detail in connections.items()
    ):
        raise ValueError("연결 정보에는 설치된 역할의 서비스(app), 채팅(session), 모델(model)을 한 줄씩 지정하세요.")


def connection_details(config, role, assignment):
    detail = config.get("agent_connections", {}).get(role, {})
    saved_app = detail.get("app")
    prefix, separator, title = assignment.partition(" · ")
    inferred_app = next((app for app in KNOWN_APPS if re.match(
        rf"^{re.escape(app)}(?=\s|$)", prefix, re.IGNORECASE,
    )), None)
    app = saved_app or inferred_app
    session = detail.get("session") or (title if separator and app else None)
    model = detail.get("model")
    if role == "conductor":
        handoff = "PM 채팅"
    elif role == "debugger" and config.get("debugger_cli") == "claude":
        app, handoff = "Claude", "Claude CLI · 검증 실패 시 호출"
    elif local_role(config, role):
        app, handoff = "Codex", "Codex CLI · 자동 실행"
    elif config.get("routes", {}).get(role) == "thread":
        app = app or "Antigravity"
        handoff = "PM 스레드 · 자동 실행"
    elif config.get("routes", {}).get(role) == "manual":
        handoff = "웹 채팅(MCP) · 짧은 파일 지시"
    elif config.get("routes", {}).get(role) == "external":
        handoff = "웹 채팅(MCP) · 짧은 파일 지시"
    else:
        handoff = "웹 채팅(MCP) · 짧은 파일 지시"
    if (role != "conductor" and local_role(config, role)) or (
        role == "debugger" and config.get("debugger_cli") == "claude"
    ):
        if saved_app and saved_app.casefold() != app.casefold():
            model, session = None, None
    if not session and assignment.casefold() not in (str(app).casefold(), "codex cli", "claude cli"):
        session = assignment
    return {"app": app, "session": session, "model": model, "handoff": handoff}


def load_assignments(root, config):
    path = root / CONTROL / "assignments.json"
    assignments = load_json(path) if path.exists() else {}
    allowed = installed_roles(config)
    if any(role not in allowed or not isinstance(ai, str) or not ai.strip()
           for role, ai in assignments.items()):
        raise ValueError("assignments.json에 설치된 역할과 담당 AI를 확인하세요.")
    if config.get("debugger_cli") == "claude":
        assignments["debugger"] = "Claude CLI"
    return assignments


def load_setup(root, config):
    path = root / CONTROL / "setup.json"
    if not path.exists():
        return None
    setup = load_json(path)
    roles = setup.get("confirmed_roles")
    if (setup.get("status") not in ("PENDING", "READY") or not isinstance(roles, list)
            or type(setup.get("role_order_confirmed")) is not bool
            or any(role not in installed_roles(config) for role in roles)
            or len(set(roles)) != len(roles)):
        raise ValueError("setup.json의 설정 상태와 확인된 역할을 점검하세요.")
    if setup["status"] == "READY" and (
        not setup["role_order_confirmed"] or set(roles) != set(installed_roles(config))
        or not set(roles).issubset(load_assignments(root, config))
    ):
        raise ValueError("모든 역할의 담당 AI와 연결이 확인되어야 설정을 완료할 수 있습니다.")
    registration_ids = setup.get("registration_ids", {})
    if not isinstance(registration_ids, dict) or any(
        role not in installed_roles(config) or role in roles or role == "conductor"
        or not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{32}", identifier)
        for role, identifier in registration_ids.items()
    ):
        raise ValueError("setup.json의 역할 등록 번호를 확인하세요.")
    return setup


def validate_state(state, config):
    status = state.get("status")
    if status not in STATUSES or state.get("project_type") != config["project_type"]:
        raise ValueError("state.json의 상태 또는 작업 유형을 확인하세요.")
    allowed = installed_roles(config)
    for field in ("active_role", "resume_role"):
        if field not in state or (state[field] is not None and state[field] not in allowed):
            raise ValueError(f"state.json의 {field}가 설치된 역할과 일치해야 합니다.")
    if (state["active_role"] is None) != (status in ("IDLE", "DONE")):
        raise ValueError("진행 중인 작업에는 담당 역할이 필요하고, IDLE·DONE에서는 active_role이 null이어야 합니다.")
    for field in ("current_task", "last_updated_by"):
        if not isinstance(state.get(field), str):
            raise ValueError(f"{field}는 문자열이어야 합니다.")
    if type(state.get("retry_count")) is not int or state["retry_count"] < 0:
        raise ValueError("retry_count는 0 이상의 정수여야 합니다.")
    if type(state.get("debugger_attempted")) is not bool:
        raise ValueError("debugger_attempted는 boolean이어야 합니다.")
    files = state.get("changed_files")
    if not isinstance(files, list):
        raise ValueError("changed_files는 목록이어야 합니다.")
    for name in files:
        if not isinstance(name, str) or not name or Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("changed_files에는 프로젝트 내부 상대 경로만 허용됩니다.")
    return state


def load_state(root, config=None):
    if config is None:
        config = load_config(root)
    return validate_state(load_json(root / CONTROL / "state.json"), config)


def pending_merges(root):
    return sorted(p.name for p in (root / CONTROL / "proposed").glob("*.md") if p.is_file())


def role_label(role, config=None):
    if role == "setup_conductor":
        return "PM · 환경 설정"
    return role_catalog(config or {}).get(role, "PM · 기존 지침 병합")


def role_identity(config, role, detail):
    app = detail["app"] or "환경 미확인"
    environment = APP_DISPLAY_NAMES.get(app.casefold(), app)
    model = detail["model"] or "모델 미확인"
    return f"{role_label(role, config)}({environment}-{model})"


def handoff_announcement(config, role, assignment):
    target = role_identity(config, role, connection_details(config, role, assignment))
    return f"{target}에게 일을 넘기겠습니다."


def missing_required_roles(root, config, required):
    catalog = role_catalog(config)
    if not isinstance(required, list) or any(not isinstance(role, str) or role not in catalog for role in required):
        raise ValueError("필요 역할은 전체 역할 목록의 ID로 지정하세요.")
    assignments = load_assignments(root, config)
    setup = load_setup(root, config)
    confirmed = set(setup["confirmed_roles"]) if setup else set(assignments)
    return [role for role in dict.fromkeys(required) if role not in confirmed or role not in assignments]


def missing_owner_choice(config, roles):
    names = ", ".join(role_label(role, config) for role in roles)
    return (
        f"이 작업에 {names} 역할이 필요하지만 배정된 담당자가 없습니다.\n"
        "이번 작업에만 쓸 임시 Codex 역할로 진행할까요, 아니면 직접 붙여넣을 프롬프트를 만들까요?"
    )


def role_overview(root, config):
    catalog = role_catalog(config)
    assignments = load_assignments(root, config)
    setup = load_setup(root, config)
    confirmed = set(setup["confirmed_roles"]) if setup else set(assignments)
    connected = []
    pending = []
    profiles = config.get("role_profiles", {})
    for role in installed_roles(config):
        if role in assignments and role in confirmed:
            detail = connection_details(config, role, assignments[role])
            parts = [role_identity(config, role, detail)]
            if detail["session"]:
                parts.append("채팅: " + detail["session"])
            parts.append("인계: " + detail["handoff"])
            if role in profiles:
                summary = profiles[role].strip().splitlines()[0]
                if len(summary) > 60:
                    summary = summary[:57] + "..."
                parts.append("성격: " + summary)
            connected.append("- " + " | ".join(parts))
        else:
            pending.append(catalog[role])
    return "\n".join([
        "연결된 정보:" + ("\n" + "\n".join(connected) if connected else " 연결 확인된 역할 없음"),
        "연결 대기: " + (", ".join(pending) or "없음"),
        "전체 역할: " + ", ".join(catalog.values()),
    ])


def registration_path(root, role, identifier):
    return root / REGISTRATIONS / f"{role}-{identifier}.json"


def role_registration(root, config, role, identifier):
    label = role_label(role, config)
    control = root / CONTROL
    if role in config.get("custom_roles", {}):
        read = (f'`{control / "config.json"}`의 custom_roles에서 `{role}` 역할을 읽고 '
                f'`{control / "common.md"}`를 확인해 주세요.')
    else:
        read = f'`{control / "prompts" / (role + ".md")}`를 읽어 주세요.'
    path = registration_path(root, role, identifier)
    receipt = {"role": role, "registration_id": identifier, "connection": {}}
    return {
        "role": role,
        "label": label,
        "prompt": "\n".join([
            f"이 프로젝트에서 {label} 역할을 맡아 주세요. 지금은 역할 연결 단계입니다.",
            f'프로젝트 폴더는 “{root}”입니다. 연결된 파일 도구나 MCP로 {read}',
            f'읽은 뒤 `{path}`에 다음 JSON을 저장해 주세요.',
            json.dumps(receipt, ensure_ascii=False),
            '현재 창에서 확인한 서비스명(app), 채팅 제목(session), 모델(model)만 "connection"에 넣어 주세요. 모르는 값은 생략하고 비밀정보나 채팅 본문은 저장하지 마세요.',
            "등록 기록 파일만 작성하고 프로젝트 설정, 작업 상태, 제품 파일은 그대로 두세요.",
            f'저장에 성공하면 “{label} 준비 완료”와 함께 확인한 서비스명·채팅 제목·모델을 한 줄로 답하고, 지휘자 채팅에서 “역할 목록”을 입력하라고 안내한 뒤 기다려 주세요.',
            "읽거나 저장할 수 없으면 막힌 경로와 권한을 알리고, 확인한 서비스명·채팅 제목·모델을 함께 적어 사용자가 지휘자 채팅에 그대로 전달할 수 있게 안내해 주세요.",
        ]),
    }


def one_off_prompt(root, config, role, task, instructions):
    if not isinstance(role, str) or role not in role_catalog(config):
        raise ValueError("전체 역할 목록에 정의된 역할로 일회성 작업을 요청하세요.")
    if not all(isinstance(value, str) and value.strip() for value in (task, instructions)):
        raise ValueError("일회성 작업의 내용과 산출물 또는 완료 조건이 필요합니다.")
    definition = config.get("custom_roles", {}).get(role)
    document = definition["instructions"] if definition else (
        root / CONTROL / "roles" / f"{role}.md"
    ).read_text(encoding="utf-8")
    persona = config.get("role_profiles", {}).get(role, "").strip()
    persona_block = f"\n\n## 부여된 임무와 성격\n{persona}" if persona else ""
    return (
        f"{role_label(role, config)} 역할의 일회성 작업입니다. 프로젝트 경로: {root}\n\n"
        f"{document.strip()}{persona_block}\n\n"
        f"이번 요청: {task.strip()}\n{instructions.strip()}\n\n"
        "프로젝트 지침과 필요한 기존 자료를 읽고 요청 범위에서만 작업하세요. "
        "사용자 변경을 보존하고, 별도 요청 없이 커밋·푸시·배포하지 마세요. "
        "역할 등록이나 기존 작업의 진행 상태는 바꾸지 마세요. .ai_orchestrator 설정·상태·요청 파일은 읽기 전용입니다. "
        "산출물 경로와 실제 확인 결과를 비밀정보 없이 docs/handoff.md에 기록하고 요약해 주세요."
    )


def next_role(root, config, state):
    setup = load_setup(root, config)
    if setup and setup["status"] == "PENDING":
        return "setup_conductor"
    if pending_merges(root) and state["status"] in ("IDLE", "DONE"):
        return "merge"
    return state["active_role"] or config["roles"][0]


def prompt_text(root, config, state, role):
    if role == "next":
        role = next_role(root, config, state)
    if role == "setup_conductor":
        if next_role(root, config, state) != role:
            raise ValueError("현재 지휘자 환경 설정을 진행할 단계가 아닙니다.")
    elif role == "merge":
        if not pending_merges(root):
            raise ValueError("병합을 기다리는 문서가 없습니다.")
    elif role not in installed_roles(config):
        raise ValueError(f"{role} 역할이 이 프로젝트에 설치되지 않았습니다.")
    persona = config.get("role_profiles", {}).get(role, "").strip()
    persona_block = f"\n\n## 부여된 임무와 성격\n{persona}\n" if persona else ""
    definition = config.get("custom_roles", {}).get(role)
    if definition:
        common = (root / CONTROL / "common.md").read_text(encoding="utf-8")
        return (
            f"# {role_label(role, config)} ({role})\n\n"
            f"프로젝트 경로: {root}\n\n{definition['instructions'].strip()}{persona_block}\n\n{common}"
        )
    text = (root / CONTROL / "prompts" / f"{role}.md").read_text(encoding="utf-8")
    return f"{text.rstrip()}{persona_block}\n" if persona_block else text


def copy_text(text):
    if shutil.which("pbcopy"):
        subprocess.run(["pbcopy"], input=text, text=True, encoding="utf-8", check=True)
        return
    if shutil.which("clip"):
        subprocess.run(["clip"], input=text, text=True, check=True)
        return
    raise ValueError("클립보드 복사 도구(pbcopy 또는 clip)가 없습니다. --copy 없이 실행해 출력 내용을 복사하세요.")


def next_instruction(root, config, state):
    target_role = next_role(root, config, state)
    if target_role == "setup_conductor":
        return "지휘자 채팅에서 역할 연결을 시작하거나 이어가세요."
    target = role_label(target_role, config)
    if state["status"] == "BLOCKED":
        return f"{target}에게 차단 원인을 해결한 뒤 재개를 요청하세요."
    if state["status"] == "ACTIVE" and local_role(config, target_role):
        return f"{target} 역할을 Codex CLI로 실행하세요."
    if state["status"] == "DONE" and not pending_merges(root):
        return f"새 작업을 시작하려면 {target}에게 다음 요청을 전달하세요."
    if target_role == "conductor" and (root / CONDUCTOR_START).is_file():
        return "지휘자 채팅에서 시작 파일을 읽도록 요청하세요."
    return f"{target} 역할을 맡길 AI 채팅에 아래 문구를 보내세요."


def setup_guide(root):
    if (root / CONDUCTOR_START).is_file():
        return conductor_entry(root)
    prompt = root / CONTROL / "prompts/setup_conductor.md"
    if not prompt.is_file():
        raise ValueError(f"지휘자 환경 설정 문서가 없습니다: {prompt}")
    return "\n".join([
        "지휘자 역할을 맡길 AI 채팅에 아래 문구를 보내세요.",
        "채팅에 보낼 문구",
        f"  프로젝트 작업 경로는 {root}입니다.",
        f"  MCP나 파일 도구로 {prompt}를 읽고 지휘자 역할로 환경 설정을 시작하거나 이어가 주세요.",
        "  필요한 역할과 순서를 정하고, 새 역할의 등록 문구를 한 번에 하나씩 보여 주세요.",
        "  제가 고른 채팅에 붙여넣고 준비 완료를 알려 주면 다음 역할을 연결해 주세요.",
        "  CLI 자동 등록은 제가 명시적으로 요청한 역할에만 적용해 주세요.",
        "  마지막 역할까지 확인하면 환경 설정을 완료하고 사용 방법만 알려 주세요. 실제 작업은 다음 요청을 기다려 주세요.",
        "파일을 직접 읽을 수 없으면 위 지휘자 환경 설정 문서의 내용을 채팅에 붙여넣으세요. 설정 기록에는 프로젝트 쓰기 권한이 필요합니다.",
    ])


def conductor_entry(root):
    separator = "============================"
    return "\n".join([
        "PM 역할을 맡길 채팅창에 작업 디렉토리를 연결하세요. 파일 도구 또는 MCP로 이 폴더를 읽을 수 있어야 합니다.",
        f"작업 디렉토리: {root}",
        "구분선 사이의 한 줄만 복사해 PM 채팅창에 붙여넣고 실행하세요.",
        "",
        separator,
        "",
        f'“{root / CONDUCTOR_START}” 파일을 읽고 PM 역할을 시작해 주세요.',
        "",
        separator,
        "",
    ])


def write_web_task_file(root, config, state, role):
    tasks_dir = root / CONTROL / "tasks"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    task_file = tasks_dir / f"{role}.md"
    role_prompt = prompt_text(root, config, state, role)
    task_line = state["current_task"] or "현재 작업 요청"
    content = "\n".join([
        f"# {role_label(role, config)} 작업 지시서",
        "",
        f"- 프로젝트 경로: `{root}`",
        f"- 현재 작업: {task_line}",
        f"- 참고 파일: `{root / 'docs/brief.md'}`(있다면), `{root / 'docs/handoff.md'}`, `{root / CONTROL / 'state.json'}`, `{root / CONTROL / 'presets/deliverable_templates.md'}`(산출물 양식)",
        "",
        "## 수행 규칙",
        role_prompt.strip(),
        "",
        "## 완료 시 남길 곳",
        f"- 작업 결과와 산출물 경로를 `{root / 'docs/handoff.md'}`에 기록하세요.",
        f"- `{root / CONTROL / 'state.json'}`에 다음 담당(또는 `DONE`)과 `last_updated_by: \"{role}\"`을 갱신한 뒤 완료를 보고하세요.",
        "",
    ])
    task_file.write_text(content, encoding="utf-8")
    return task_file


def web_short_instruction(root, config, state, role):
    task_file = write_web_task_file(root, config, state, role)
    return (
        f"“{task_file}” 파일을 읽고 작업을 수행한 뒤, "
        f"결과를 “{root / 'docs/handoff.md'}”와 “{root / CONTROL / 'state.json'}”에 남겨 주세요.\n"
        "웹 채팅 작업이 끝나면 PM 채팅에 “작업완료”라고 입력해 주세요."
    )


def handoff_guide(root, config, state, runner_command="python3 .ai_orchestrator/flow.py run"):
    target = next_role(root, config, state)
    if target == "setup_conductor":
        return setup_guide(root)
    assignments = load_assignments(root, config)
    missing = [role for role in installed_roles(config) if role not in assignments]
    if missing:
        return missing_owner_choice(config, missing)
    if target == "conductor" and (root / CONDUCTOR_START).is_file():
        return f"보낼 채팅: {assignments[target]} (PM)\n{conductor_entry(root)}"
    prompt = root / CONTROL / "prompts" / f"{target}.md"
    custom = target in config.get("custom_roles", {})
    if not custom and not prompt.is_file():
        raise ValueError(f"역할 파일이 없습니다: {prompt}")
    if state["status"] == "BLOCKED" and local_role(config, target):
        return (
            f"{role_label(target, config)} · Codex CLI 실행이 중단됐습니다. "
            "docs/handoff.md와 docs/error_log.md(있는 경우)를 확인하고 지휘자에게 재개를 요청하세요."
        )
    if state["status"] == "ACTIVE" and local_role(config, target):
        return "\n".join([
            handoff_announcement(config, target, assignments[target]),
            f"현재 역할: {role_label(target, config)} · Codex CLI 자동 실행",
            f"프로젝트: {root}",
            f"실행: {runner_command}",
        ])
    lines = [
        next_instruction(root, config, state),
    ]
    assigned_chat = assignments.get("conductor" if target == "merge" else target)
    if assigned_chat:
        if target not in ("conductor", "merge") and state["status"] == "ACTIVE":
            lines.insert(0, handoff_announcement(config, target, assigned_chat))
        lines.append(f"보낼 채팅: {assigned_chat} ({role_label(target, config)})")
        if target not in ("conductor", "merge") and state["status"] == "ACTIVE":
            details = connection_details(config, target, assigned_chat)
            lines.append(f"인계: {details['handoff']}")
    read_role = (
        f"  .ai_orchestrator/config.json의 custom_roles에서 {target} 역할을 읽고, .ai_orchestrator/common.md를 따르세요."
        if custom else f"  연결된 MCP 또는 파일 도구로 다음 역할 파일을 직접 읽고 지침을 따라 주세요: {prompt}"
    )
    lines.extend([
        "채팅에 보낼 문구",
        f"  프로젝트 작업 경로는 {root}입니다.",
        read_role,
        "  프로젝트의 .ai_orchestrator/config.json, .ai_orchestrator/state.json, docs/handoff.md와 관련 기존 지침도 읽어 주세요.",
        "  역할별로 연결한 채팅은 .ai_orchestrator/assignments.json에서 확인하세요.",
        "  산출물 저장에는 이 폴더의 쓰기 권한이 필요합니다. 빌드·테스트가 포함되면 이 폴더에서 명령을 실행할 도구도 확인해 주세요.",
        "  접근할 수 없으면 읽었다고 가정하지 말고, 접근하지 못한 경로와 필요한 권한을 알려 주세요.",
    ])
    if target == "conductor":
        lines.extend([
            "  지휘자로서 요청과 연결된 역할을 확인해 주세요. 역할명으로 기록된 채팅도 사용자가 연결한 채팅입니다.",
            "  후속 역할의 서비스와 전송 수단을 따로 확인해 주세요. 수동이면 직접 전송할 수 없는 이유, 대상 채팅과 문구를 안내해 주세요. codex면 상태를 ACTIVE로 넘긴 뒤 아래 실행기를 호출해 주세요.",
            f"  실행기: {runner_command}",
            "  명령 실행 도구가 없으면 로컬 연결에 dispatch.json으로 요청을 보내세요. 연결이 닫혀 있으면 start.command를 다시 열도록 안내하세요.",
        ])
    if state["status"] == "ACTIVE":
        lines.append("  docs/brief.md와 docs/handoff.md의 현재 요청과 완료 조건을 기준으로 이 역할을 진행해 주세요.")
    else:
        lines.append("  요청과 완료 조건: [원하는 결과물과 확인할 기준을 적으세요.]")
    if custom:
        lines.extend(["", f"파일 도구가 없다면 프로젝트 폴더에서 python3 .ai_orchestrator/flow.py prompt {target}으로 지침을 확인해 전달하세요."])
    else:
        lines.extend([
            "",
            "AI가 역할 파일을 읽을 수 없을 때는 위 파일을 첨부하거나 내용을 보내세요. 실제 파일 작업에는 프로젝트 접근 권한이 필요합니다.",
        ])
    return "\n".join(lines)


def doctor(root, config):
    files = [CONTROL / name for name in ("common.md", "flow.py", "SETUP.md", "bridge.py", "runner.py")]
    files.append(CONDUCTOR_START)
    files.append(Path("docs/handoff.md"))
    for role in installed_roles(config):
        if role in ROLES:
            files.extend((CONTROL / "roles" / f"{role}.md", CONTROL / "prompts" / f"{role}.md"))
    if "conductor" in config["roles"]:
        files.append(Path("AGENTS.md"))
    if pending_merges(root):
        files.append(CONTROL / "prompts/merge.md")
    if load_setup(root, config):
        files.append(CONTROL / "prompts/setup_conductor.md")
    missing = [str(path) for path in files if not (root / path).is_file()]
    for path in missing:
        print(f"필수 파일 없음: {path}")
    if pending_merges(root):
        print("기존 지침 병합 대기: " + ", ".join(pending_merges(root)))
    if any(role in config["roles"] for role in ("developer", "verifier")):
        tools = PROJECT_TYPES[config["project_type"]].tools
        for tool in tools:
            available = shutil.which(tool) is not None
            print(f"{tool}: " + ("명령 발견" if available else "명령 없음"))
            if not available:
                missing.append(tool)
    needs_review = bool(missing or pending_merges(root))
    print("위 항목을 확인하세요." if needs_review else "구성 정상")
    return 1 if needs_review else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="프로젝트 역할과 인계 프롬프트 확인")
    parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parent.parent)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="현재 담당자와 다음 행동")
    roles = commands.add_parser("roles", help="새 등록을 반영하고 역할 목록 확인")
    roles.add_argument("--json", action="store_true", help="갱신 결과와 다음 등록 프롬프트를 JSON으로 표시")
    commands.add_parser("guide", help="AI가 역할 파일을 직접 읽도록 요청하는 문구")
    commands.add_parser("doctor", help="설치된 역할·파일·필요 명령 확인")
    commands.add_parser("run", help="현재 로컬 역할을 실행하고 웹 역할에서는 인계 대기")
    commands.add_parser("dispatch", help="지휘자의 파일 요청을 실행하고 결과 기록")
    commands.add_parser("listen", help="로컬 연결에서 지휘자 파일 요청 대기")
    prompt = commands.add_parser("prompt", help="역할 프롬프트 출력 또는 복사")
    prompt.add_argument("role", help="next, merge 또는 프로젝트 역할 ID")
    prompt.add_argument("--copy", action="store_true", help="macOS 클립보드에 복사")
    args = parser.parse_args(argv)
    root = args.project.expanduser().resolve()
    try:
        config = load_config(root)
        state = load_state(root, config)
        if args.command == "roles":
            from bridge import refresh_roles
            summary = refresh_roles(root, sys.modules[__name__])
            if args.json:
                print(json.dumps(summary, ensure_ascii=False))
            else:
                if summary["refreshed_roles"]:
                    print("등록 갱신: " + ", ".join(
                        role_label(role, config) for role in summary["refreshed_roles"]
                    ))
                for warning in summary["refresh_warnings"]:
                    print(warning)
                print(summary["overview"])
            return 0
        if args.command == "run":
            from runner import run_roles
            return run_roles(root, sys.modules[__name__])
        if args.command in ("dispatch", "listen"):
            from bridge import dispatch, listen
            if args.command == "listen":
                listen(root, sys.modules[__name__])
                return 0
            receipt = dispatch(root, sys.modules[__name__])
            if not receipt:
                print("등록된 지휘자 요청이 없습니다.")
                return 0
            print(json.dumps(receipt, ensure_ascii=False))
            return 1 if receipt["status"] in ("ERROR", "BLOCKED") else 0
        if args.command == "doctor":
            return doctor(root, config)
        if args.command == "guide":
            print(handoff_guide(root, config, state))
            return 0
        if args.command == "status":
            setup = load_setup(root, config)
            print("프로젝트: " + str(root))
            print("작업 유형: " + PROJECT_TYPES[config["project_type"]].label)
            if setup:
                print("환경 설정: " + setup["status"])
            print("역할 순서: " + " → ".join(role_label(role, config) for role in config["roles"]))
            print("상태: " + state["status"])
            print("작업: " + (state["current_task"] or "아직 없음"))
            print("현재 담당: " + (role_label(state["active_role"], config) if state["active_role"] else "없음"))
            print("다음 행동: " + next_instruction(root, config, state))
            return 0
        target = next_role(root, config, state) if args.role == "next" else args.role
        text = prompt_text(root, config, state, target)
        if args.copy:
            copy_text(text)
            print(f"복사했습니다. {role_label(target, config)} 역할을 맡길 AI 채팅에 붙여넣으세요.")
        else:
            print(text, end="")
        return 0
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
