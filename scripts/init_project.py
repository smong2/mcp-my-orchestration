#!/usr/bin/env python3
"""Install a user-selected role workflow or copy a standalone role prompt."""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = KIT_ROOT / "templates"
spec = importlib.util.spec_from_file_location("flow_template", TEMPLATES / "flow.py")
flow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flow)
CONTROL = flow.CONTROL
KIT_VERSION = "1.10.3"


def read_template(name):
    return (TEMPLATES / name).read_text(encoding="utf-8")


def render(text, root, project_type, roles, role=""):
    profile = flow.PROJECT_TYPES.get(project_type)
    return (text.replace("{{ROLE_LABEL}}", flow.role_label(role))
            .replace("{{ROLE_ORDER}}", " → ".join(map(flow.role_label, roles)) or "사용자와 합의")
            .replace("{{PROJECT_TYPE}}", f"{profile.label} ({project_type})" if profile else project_type)
            .replace("{{PROJECT_CHECKS}}", profile.checks if profile else "작업 유형과 완료 조건을 확인한다.")
            .replace("{{RUNNER_COMMAND}}", runner_command(root))
            .replace("{{PROJECT_ROOT}}", str(root)))


def build_prompt(role, root, project_type, roles):
    header = render(read_template("prompt_header.md"), root, project_type, roles, role)
    document = render(read_template(f"roles/{role}.md"), root, project_type, roles, role)
    return "\n\n".join((header.strip(), document.strip(), read_template("common.md").strip())) + "\n"


def safe_destination(root, relative):
    path = root / relative
    if not path.resolve().is_relative_to(root) or path.is_symlink():
        raise ValueError(f"안전하게 설치할 수 없는 심볼릭 링크가 있습니다: {relative}")
    for parent in path.parents:
        if parent == root:
            break
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            raise ValueError(f"디렉터리를 만들 수 없는 경로입니다: {parent.relative_to(root)}")
    if path.exists() and not path.is_file():
        raise ValueError(f"파일 위치에 디렉터리가 있습니다: {relative}")
    return path


def json_text(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def setup_files(root, project_type):
    files = {}
    for role in flow.ROLES:
        files[CONTROL / "roles" / f"{role}.md"] = render(
            read_template(f"roles/{role}.md"), root, project_type, [], role,
        )
        files[CONTROL / "prompts" / f"{role}.md"] = build_prompt(role, root, project_type, [])
    files[CONTROL / "prompts/setup_conductor.md"] = render(
        read_template("roles/setup_conductor.md"), root, project_type, [], "conductor",
    )
    files[CONTROL / "setup.json"] = json_text({
        "status": "PENDING", "role_order_confirmed": False, "confirmed_roles": [],
    })
    return files


def managed_files(root, project_type):
    files = setup_files(root, project_type)
    del files[CONTROL / "setup.json"]
    for name in ("flow.py", "runner.py", "bridge.py", "common.md"):
        files[CONTROL / name] = read_template(name)
    for name in ("presets/it_roles.json", "presets/deliverable_templates.md"):
        files[CONTROL / name] = read_template(name)
    for name in ("SETUP.md", flow.CONDUCTOR_START.name):
        files[CONTROL / name] = render(read_template(name), root, project_type, [])
    return files


def write_missing_files(root, files):
    destinations = {path: safe_destination(root, path) for path in files}
    for relative, content in files.items():
        path = destinations[relative]
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as handle:
                handle.write(content)


def initialize(root, project_type, roles=None, on_failure=None, debugger_cli=None):
    root = root.expanduser().resolve()
    guided = roles is None
    if guided:
        roles = ["conductor"]
    flow.validate_roles(roles, on_failure)
    if project_type not in flow.PROJECT_TYPES:
        raise ValueError("지원하는 작업 유형을 선택하세요: " + ", ".join(flow.PROJECT_TYPES))
    if debugger_cli not in (None, "claude") or (debugger_cli and not on_failure):
        raise ValueError("디버거 CLI를 지정하려면 오류 인계용 디버거가 필요합니다.")
    if root.exists() and not root.is_dir():
        raise ValueError("프로젝트 경로가 디렉터리가 아닙니다.")
    pubspec, package = (root / "pubspec.yaml").is_file(), (root / "package.json").is_file()
    if (project_type == "web" and pubspec) or (project_type == "flutter" and package and not pubspec):
        raise ValueError("선택한 유형이 루트의 프로젝트 파일과 충돌합니다.")
    config_file = safe_destination(root, CONTROL / "config.json")
    state_file = safe_destination(root, CONTROL / "state.json")
    config = {"schema_version": 2, "project_root": str(root), "project_type": project_type,
              "roles": roles, "on_failure": on_failure, "debugger_cli": debugger_cli}
    existing_install = config_file.exists()
    if existing_install:
        old = flow.load_config(root)
        if guided and old["project_type"] == project_type and state_file.exists():
            flow.load_state(root, old)
            return root
        if any(old.get(key) != value for key, value in config.items()):
            raise ValueError("기존 유형 또는 역할 순서와 다릅니다. 진행 중인 인계를 보존하려면 설정 변경을 먼저 검토하세요.")
        if state_file.exists():
            flow.load_state(root, old)
    elif state_file.exists():
        raise ValueError("기존 상태 파일이 있습니다. 역할 흐름에 옮길 작업 기록을 먼저 확인하세요.")

    planned = managed_files(root, project_type)
    planned[Path("docs/handoff.md")] = read_template("handoff.md")
    if "conductor" in roles:
        planned[Path("AGENTS.md")] = read_template("AGENTS.md")
    if not existing_install:
        for path, content in list(planned.items()):
            if path == Path("AGENTS.md") or path.parent == CONTROL / "roles" or path == CONTROL / "common.md":
                target = safe_destination(root, path)
                if target.exists():
                    existing_text = target.read_text(encoding="utf-8")
                    if existing_text != content and "# MCP Orchestration (OC Kit)" not in existing_text:
                        planned[CONTROL / "proposed" / path.name] = content
    if any(path.parent == CONTROL / "proposed" for path in planned) or flow.pending_merges(root):
        planned[CONTROL / "prompts/merge.md"] = build_prompt("merge", root, project_type, roles)

    # Write the config before the initial state to make incomplete installs retryable.
    planned[CONTROL / "config.json"] = json_text(config)
    planned[CONTROL / "state.json"] = json_text({
        "status": "IDLE", "project_type": project_type, "active_role": None,
        "resume_role": None, "retry_count": 0, "debugger_attempted": False,
        "current_task": "", "changed_files": [], "last_updated_by": "USER",
    })
    if guided:
        planned[CONTROL / "setup.json"] = json_text({
            "status": "PENDING", "role_order_confirmed": False, "confirmed_roles": [],
        })
    planned[CONTROL / "version.json"] = json_text({"version": KIT_VERSION})
    write_missing_files(root, planned)
    flow.load_state(root)
    print(f"프로젝트 준비: {root}")
    print("작업 유형: " + flow.PROJECT_TYPES[project_type].label)
    if not guided:
        print("역할 순서: " + " → ".join(map(flow.role_label, roles)))
    if on_failure:
        print("검증 실패 시 추가 담당: " + flow.role_label(on_failure))
    print(f"사용 안내: {root / CONTROL / 'SETUP.md'}")
    return root


def parse_roles(value):
    return [part.strip().lower() for part in value.split(",")]


def confirm_project_root(allow_create):
    while True:
        value = input("프로젝트 폴더 경로 (따옴표 없이 입력, Ctrl+U로 지우기): ").strip()
        if not value:
            print("경로를 입력하세요.")
            continue
        root = Path(value).expanduser().resolve()
        print(f"확인한 절대 경로: {root}")
        if root.is_dir():
            question = "기존 폴더입니다. 이 경로를 사용할까요? (y/N): "
        elif root.exists():
            print("해당 경로는 폴더가 아닌 파일입니다. 다른 경로를 입력하세요.")
            continue
        elif allow_create:
            question = "폴더가 아직 없습니다. 이 경로에 새 폴더를 만들까요? (y/N): "
        else:
            print("폴더가 없습니다. 기존 프로젝트 경로를 다시 입력하세요.")
            continue
        if input(question).strip().lower() in ("y", "yes", "예"):
            return root
        print("프로젝트 경로를 다시 입력하세요.")


def project_guide(root, prepare=True):
    config = flow.load_config(root)
    state = flow.load_state(root, config)
    if prepare and not flow.load_setup(root, config):
        assignments = flow.load_assignments(root, config)
        if any(role not in assignments for role in flow.installed_roles(config)):
            write_missing_files(root, setup_files(root, config["project_type"]))
    return flow.handoff_guide(root, config, state, runner_command(root))


def runner_command(root):
    return shlex.join(["python3", str(KIT_ROOT / "scripts/init_project.py"), "run", str(root)])


def load_runner():
    path = TEMPLATES / "runner.py"
    runner_spec = importlib.util.spec_from_file_location("role_runner", path)
    runner = importlib.util.module_from_spec(runner_spec)
    runner_spec.loader.exec_module(runner)
    return runner


def run_project(root):
    return load_runner().run_roles(root, flow, runner_command(root))


def installed_version(root):
    marker = safe_destination(root, CONTROL / "version.json")
    if not marker.is_file():
        return None
    version = flow.load_json(marker).get("version")
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("version.json의 프로그램 버전을 확인하세요.")
    return version


def request_idle_bridge_close(root, runner, *, stop_session=None):
    marker = safe_destination(root, CONTROL / "bridge.json")
    if not stop_session and (not marker.is_file() or flow.load_json(marker).get("upgrade_protocol") != 1):
        return False
    try:
        with runner.project_lock(root, CONTROL / "dispatch.lock"):
            with runner.project_lock(root, CONTROL / "runner.lock"):
                if not marker.is_file():
                    return False
                bridge = flow.load_json(marker)
                session = bridge.get("session")
                updated_at = bridge.get("updated_at")
                if (bridge.get("status") != "READY" or bridge.get("upgrade_protocol") != 1
                        or not isinstance(session, str) or type(updated_at) not in (float, int)):
                    return False
                if (stop_session and session != stop_session) or (not stop_session and time.time() - updated_at > 10):
                    return False
                request = safe_destination(root, CONTROL / "dispatch.json")
                if request.is_file():
                    receipt = safe_destination(root, CONTROL / "dispatch_result.json")
                    result = flow.load_json(receipt) if receipt.is_file() else {}
                    if result.get("id") != flow.load_json(request).get("id") or result.get("status") == "RUNNING":
                        raise ValueError("처리 중이거나 대기 중인 지휘자 요청이 있습니다. 완료 뒤 다시 시도하세요.")
                target = safe_destination(root, CONTROL / "upgrade_request.json")
                runner.write_json(target, {"session": session, "valid_until": time.time() + 6,
                                           "reason": "stop" if stop_session else "update"})
    except runner.LockBusy:
        raise ValueError("지휘자 요청 또는 로컬 역할을 실행 중입니다. 완료 뒤 다시 시도하세요.") from None
    return True


def wait_for_bridge_lock(root, runner, held):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        try:
            held.enter_context(runner.project_lock(root, CONTROL / "bridge.lock"))
            return True
        except runner.LockBusy:
            time.sleep(0.1)
    return False


def acquire_upgrade_bridge(root, runner, held):
    lock = CONTROL / "bridge.lock"
    try:
        held.enter_context(runner.project_lock(root, lock))
        return
    except runner.LockBusy:
        if not request_idle_bridge_close(root, runner):
            raise ValueError(
                "기존 start.command의 대기 연결이 열려 있습니다. 작업이 끝나면 "
                "그 터미널에서 Ctrl+C로 연결을 닫고 업데이트를 다시 실행하세요."
            ) from None
    print("작업이 없는 대기 연결에 종료를 요청했습니다.", flush=True)
    if not wait_for_bridge_lock(root, runner, held):
        raise ValueError("대기 연결이 종료 요청에 응답하지 않았습니다. 잠시 뒤 다시 시도하세요.")


def upgrade_project(root, config):
    runner = load_runner()
    locks = (
        ("dispatch.lock", "지휘자 요청을 처리 중입니다. 요청이 끝난 뒤 업데이트를 다시 실행하세요."),
        ("runner.lock", "로컬 역할 실행 또는 역할 설정이 진행 중입니다. 완료된 뒤 업데이트를 다시 실행하세요."),
    )
    with ExitStack() as held:
        acquire_upgrade_bridge(root, runner, held)
        for name, message in locks:
            try:
                held.enter_context(runner.project_lock(root, CONTROL / name))
            except runner.LockBusy:
                raise ValueError(message) from None
        backup = replace_managed_files(root, config)
    print(f"오케스트레이션 {KIT_VERSION} 업데이트 완료. 이전 프로그램 파일: {backup}")


def replace_managed_files(root, config):
    files = managed_files(root, config["project_type"])
    files[CONTROL / "prompts/merge.md"] = build_prompt("merge", root, config["project_type"], config["roles"])
    files[CONTROL / "version.json"] = json_text({"version": KIT_VERSION})
    destinations = {relative: safe_destination(root, relative) for relative in files}
    backups = root / CONTROL / "backups"
    if not backups.resolve().is_relative_to(root) or backups.is_symlink():
        raise ValueError("업데이트 백업 위치를 확인하세요.")
    backups.mkdir(exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="pre-update-", dir=backups))
    updated = []
    try:
        for relative, content in files.items():
            path = destinations[relative]
            previous = path.read_bytes() if path.exists() else None
            if previous == content.encode("utf-8"):
                continue
            if previous is not None:
                saved = backup / relative.relative_to(CONTROL)
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_bytes(previous)
            path.parent.mkdir(parents=True, exist_ok=True)
            updated.append((path, previous))
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                try:
                    handle.write(content.encode("utf-8"))
                    handle.close()
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
    except (OSError, KeyboardInterrupt):
        for path, previous in reversed(updated):
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(previous)
        raise
    return backup


def connections_dir():
    configured = os.getenv("OC_KIT_CONNECTIONS_DIR")
    if configured:
        return Path(configured).expanduser()
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData/Local"))
        return base / "OC Kit/connections"
    return Path.home() / "Library/Application Support/OC Kit/connections"


def lock_is_held(root, name):
    return load_runner().lock_is_held(safe_destination(root, CONTROL / name))


def live_connection(root):
    marker = safe_destination(root, CONTROL / "bridge.json")
    if not marker.is_file() or not lock_is_held(root, "bridge.lock"):
        return None
    bridge = flow.load_json(marker)
    if (bridge.get("status") == "READY" and isinstance(bridge.get("session"), str)
            and type(bridge.get("pid")) is int and bridge["pid"] > 1):
        try:
            os.kill(bridge["pid"], 0)
        except (ProcessLookupError, PermissionError, OSError):
            return None
        return bridge
    return None


def start_background(root):
    registry = connections_dir()
    registry.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = hashlib.sha256(os.fsencode(root)).hexdigest()
    runner = load_runner()
    runner.write_json(registry / f"{key}.json", {"project_root": str(root)})
    if live_connection(root):
        return False

    log = safe_destination(root, CONTROL / "bridge.log")
    popen_kwargs = {}
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True
    with os.fdopen(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND | runner.O_NOFOLLOW, 0o600), "ab") as output:
        child = subprocess.Popen([sys.executable, str(root / CONTROL / "flow.py"), "listen"],
                                 cwd=root, stdin=subprocess.DEVNULL, stdout=output,
                                 stderr=subprocess.STDOUT, **popen_kwargs)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        bridge = live_connection(root)
        if bridge:
            return bridge["pid"] == child.pid
        if child.poll() is not None:
            break
        time.sleep(0.05)
    raise ValueError(f"백그라운드 연결 시작을 확인하지 못했습니다. 연결 로그: {log}")


def running_connections():
    running = []
    for entry in connections_dir().glob("*.json"):
        try:
            root = Path(flow.load_json(entry)["project_root"])
            if root.is_absolute() and root == root.resolve():
                bridge = live_connection(root)
                if bridge:
                    running.append((root, bridge))
        except (KeyError, OSError, TypeError, ValueError):
            continue
    return sorted(running, key=lambda item: str(item[0]).casefold())


def connection_activity(root):
    if lock_is_held(root, "dispatch.lock") or lock_is_held(root, "runner.lock"):
        return "요청 처리 중"
    request = safe_destination(root, CONTROL / "dispatch.json")
    receipt = safe_destination(root, CONTROL / "dispatch_result.json")
    if request.is_file() and (
        not receipt.is_file() or flow.load_json(request).get("id") != flow.load_json(receipt).get("id")
    ):
        return "요청 대기 중"
    return "연결 대기 중"


def show_connection(root, bridge):
    config = flow.load_config(root)
    state = flow.load_state(root, config)
    print(f"프로젝트: {root}")
    print(f"연결: {connection_activity(root)} (PID {bridge['pid']})")
    if bridge.get("dashboard_url"):
        print(f"대시보드: {bridge['dashboard_url']}")
    if type(bridge.get("started_at")) in (int, float):
        print("시작 시각: " + datetime.fromtimestamp(bridge["started_at"]).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"))
    print(f"버전: {installed_version(root) or '미확인'}")
    print(f"프로젝트 유형: {flow.PROJECT_TYPES[config['project_type']].label}")
    print(f"작업 상태: {state['status']}")
    print(f"현재 작업: {state['current_task'] or '없음'}")
    if state["active_role"]:
        print("현재 담당: " + flow.role_label(state["active_role"], config))
    log = root / CONTROL / "bridge.log"
    if log.is_file():
        print(f"연결 로그: {log}")


def connection_menu():
    runner = load_runner()
    while True:
        running = running_connections()
        if not running:
            print("실행 중인 오케스트레이션이 없습니다.")
            return 0
        print("실행 중인 오케스트레이션")
        for index, (root, bridge) in enumerate(running, 1):
            print(f"  {index}. {root} (PID {bridge['pid']})")
        selection = input("프로젝트 번호를 입력하세요 (0 = 나가기): ").strip()
        if selection in ("", "0"):
            return 0
        if not selection.isdecimal() or not 1 <= int(selection) <= len(running):
            print("목록에 있는 번호를 입력하세요.")
            continue
        root, bridge = running[int(selection) - 1]
        print(f"선택한 프로젝트: {root}")
        action = input("1. 상세 정보  2. 종료  0. 목록으로: ").strip()
        try:
            if action == "1":
                current = live_connection(root)
                if current and current["session"] == bridge["session"]:
                    show_connection(root, current)
                else:
                    print("연결이 변경되었습니다. 목록을 다시 확인하세요.")
            elif action == "2":
                if input("이 프로젝트의 백그라운드 연결을 종료할까요? (y/N): ").strip().lower() not in ("y", "yes", "예"):
                    continue
                if not request_idle_bridge_close(root, runner, stop_session=bridge["session"]):
                    print("연결이 변경되었습니다. 목록을 다시 확인하세요.")
                    continue
                with ExitStack() as held:
                    if not wait_for_bridge_lock(root, runner, held):
                        raise ValueError("대기 연결이 종료 요청에 응답하지 않았습니다. 잠시 뒤 다시 시도하세요.")
                print(f"종료했습니다: {root}")
            elif action not in ("", "0"):
                print("0, 1, 2 중에서 선택하세요.")
        except (OSError, ValueError) as exc:
            print(f"오류: {exc}", file=sys.stderr)


def launch_project(root):
    if (root / CONTROL / "config.json").is_file():
        config = flow.load_config(root)
        flow.load_state(root, config)
        version = installed_version(root)
        print(f"이미 등록된 프로젝트입니다. 설치 버전: {version or '버전 기록 없음'}")
        if version and tuple(map(int, version.split("."))) > tuple(map(int, KIT_VERSION.split("."))):
            print(f"설치 버전이 이 도구({KIT_VERSION})보다 최신입니다.")
            return False
        if version != KIT_VERSION:
            answer = input(f"최신 버전 {KIT_VERSION}으로 교체할까요? (y/N): ").strip().lower()
            if answer in ("y", "yes", "예"):
                upgrade_project(root, config)
            else:
                print("업데이트를 건너뛰어 백그라운드 연결은 시작하지 않았습니다. 현재 설치의 지휘자 문구를 표시합니다.")
                print(project_guide(root, prepare=False))
                return False
    else:
        initialize(root, "general")
        config = flow.load_config(root)
    start = flow.CONDUCTOR_START
    if not safe_destination(root, start).is_file():
        write_missing_files(root, {start: render(read_template(start.name), root, config["project_type"], [])})
    print(flow.conductor_entry(root), flush=True)
    return True


def menu(background=False, project=None):
    # Importing readline activates Unicode-aware editing for input() on a TTY.
    if sys.stdin.isatty() and sys.stdout.isatty():
        try:
            import readline  # noqa: F401
        except ImportError:
            pass
    if project is not None:
        root = project.expanduser().resolve()
        if root.exists() and not root.is_dir():
            raise ValueError("프로젝트 경로가 디렉터리가 아닙니다.")
        root.mkdir(parents=True, exist_ok=True)
        print(f"대상 프로젝트 폴더: {root}")
    else:
        root = confirm_project_root(allow_create=True)
    if launch_project(root) and (background or (sys.stdin.isatty() and sys.stdout.isatty())):
        if start_background(root):
            print("오케스트레이션이 백그라운드에서 실행됩니다.")
        else:
            print("이 프로젝트의 오케스트레이션이 이미 실행 중입니다.")
        bridge = live_connection(root)
        if bridge and bridge.get("dashboard_url"):
            print(f"진행 대시보드: {bridge['dashboard_url']}")
        if os.name == "nt":
            command = f'"{KIT_ROOT / "start.bat"}" -list'
        else:
            command = shlex.join(["zsh", str(KIT_ROOT / "start.command"), "-list"])
        print(f"실행 중인 프로젝트를 보거나 종료하려면 이 명령을 입력하세요: {command}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="프로젝트에 역할을 설치하거나 독립 역할 프롬프트 복사")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="프로젝트에 지휘자 환경 설정 준비")
    init.add_argument("project", type=Path)
    init.add_argument("--type", choices=flow.PROJECT_TYPES, required=True)
    init.add_argument("--roles", type=parse_roles, help="이미 합의한 역할 ID를 순서대로 지정")
    init.add_argument("--on-failure", choices=["debugger"], help="검증 실패에만 추가할 역할")
    init.add_argument("--debugger-cli", choices=["claude"], help="조건을 확인한 뒤 검증자가 사용할 디버거 CLI")
    role = commands.add_parser("role", help="프로젝트 설정 없이 역할 프롬프트 출력")
    role.add_argument("id", choices=flow.ROLES)
    role.add_argument("--copy", action="store_true")
    run = commands.add_parser("run", help="프로젝트의 현재 로컬 역할 실행")
    run.add_argument("project", type=Path)
    menu_parser = commands.add_parser("menu", help="대화형 시작 메뉴")
    menu_parser.add_argument("--background", action="store_true", help="설정 후 백그라운드 연결 시작")
    menu_parser.add_argument("--project", type=Path, help="질문 없이 바로 실행할 프로젝트 폴더")
    commands.add_parser("list", help="실행 중인 백그라운드 연결의 상세 정보 및 종료")
    args = parser.parse_args(argv)
    try:
        if args.command == "menu":
            return menu(args.background, args.project)
        if args.command == "list":
            return connection_menu()
        if args.command == "run":
            return run_project(args.project.expanduser().resolve())
        if args.command == "role":
            text = build_prompt(args.id, "사용자에게 확인", "사용자에게 확인", [])
            if args.copy:
                flow.copy_text(text)
                print(f"복사했습니다. {flow.role_label(args.id)} 역할을 맡길 AI에 붙여넣으세요.")
            else:
                print(text, end="")
            return 0
        root = initialize(args.project, args.type, args.roles, args.on_failure, args.debugger_cli)
        print(project_guide(root))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    except (EOFError, KeyboardInterrupt):
        print("\n종료했습니다.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
