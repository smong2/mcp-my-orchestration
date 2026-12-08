"""Run a project's configured Codex stages until a human handoff is needed."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:
    fcntl = None

try:
    import msvcrt
except ImportError:
    msvcrt = None

O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


class LockBusy(ValueError):
    """An execution or configuration request already holds the project lock."""


def _acquire_nonblocking_lock(handle):
    if fcntl is not None:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LockBusy("이 프로젝트에서 같은 작업이 이미 진행 중입니다.") from None
    elif msvcrt is not None:
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise LockBusy("이 프로젝트에서 같은 작업이 이미 진행 중입니다.") from None


def _release_lock(handle):
    if msvcrt is not None:
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass


def lock_is_held(path):
    if not path.exists() or path.is_symlink():
        return False
    try:
        with os.fdopen(os.open(path, os.O_RDWR | O_NOFOLLOW), "r+b") as handle:
            try:
                _acquire_nonblocking_lock(handle)
                _release_lock(handle)
                return False
            except LockBusy:
                return True
    except (FileNotFoundError, PermissionError):
        return False
    except OSError:
        return True


@contextmanager
def project_lock(root, relative):
    lock = root / relative
    if lock.is_symlink() or not lock.parent.resolve().is_relative_to(root):
        raise ValueError("프로젝트 밖에서는 실행 잠금을 만들 수 없습니다.")
    flags = os.O_RDWR | os.O_CREAT | O_NOFOLLOW
    with os.fdopen(os.open(lock, flags, 0o600), "r+b") as handle:
        _acquire_nonblocking_lock(handle)
        try:
            yield
        finally:
            _release_lock(handle)


def write_json(path, data):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def codex_subscription(root):
    executable = shutil.which("codex")
    if not executable:
        raise ValueError("Codex CLI를 찾을 수 없습니다.")
    env = os.environ.copy()
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"):
        env.pop(name, None)
    status = subprocess.run(
        [executable, "login", "status"], cwd=root, env=env,
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15,
    )
    if status.returncode or "Logged in using ChatGPT" not in status.stdout + status.stderr:
        raise ValueError("Codex의 ChatGPT 구독 로그인이 확인되지 않았습니다. codex login으로 로그인해 주세요.")
    return executable, env


def role_prompt(flow, root, config, state, role):
    prompt = flow.prompt_text(root, config, state, role)
    return prompt + f"""

## 로컬 실행기에서 전달한 실제 작업

프로젝트 루트는 {root}이며 현재 담당은 {role}이다.
현재 프로젝트 유형은 {config["project_type"]}이다. 확인 기준: {flow.PROJECT_TYPES[config["project_type"]].checks}
state.json, docs/brief.md(있다면), docs/handoff.md를 읽고 현재 배정된 역할 하나만 수행한다.
현재 작업 요청은 state.json의 current_task와 인계 기록에서 확인한다.
새 작업을 만들거나 routes, 설정, 실행기를 바꾸지 않는다.
실제 완료 근거를 docs/handoff.md에 기록하고 state.json의 다음 담당 또는 DONE을 갱신한다.
last_updated_by는 현재 역할 ID인 {role}로 기록한다.
결정이나 권한이 필요하면 BLOCKED와 필요한 한 가지 조치를 기록하고 종료한다.
다음 역할 호출과 검수는 실행기가 맡는다. dispatch.json, dispatch_result.json, 리뷰·잠금 파일은 수정하지 않는다.
기존 규칙의 Claude 디버거 예외가 설정된 검증 단계만 그 규칙을 따른다.
"""


def codex_command(executable, root, sandbox):
    return [executable, "exec", "--ignore-user-config", "-c", 'model_provider="openai"',
            "-c", 'forced_login_method="chatgpt"', "--sandbox", sandbox,
            "--skip-git-repo-check", "-C", str(root)]


def review_role(root, role, codex, request=None):
    executable, env = codex
    schema = {
        "type": "object",
        "properties": {
            "approved": {"type": "boolean"},
            "summary": {"type": "string"},
        },
        "required": ["approved", "summary"],
        "additionalProperties": False,
    }
    with tempfile.TemporaryDirectory() as directory:
        schema_path = Path(directory) / "review-schema.json"
        output_path = Path(directory) / "review.json"
        write_json(schema_path, schema)
        prompt = (
            f"지휘자 검수 단계입니다. 프로젝트 루트는 {root}, 완료를 보고한 역할은 {role}입니다.\n"
            "docs/brief.md(있다면), docs/handoff.md, .ai_orchestrator/state.json과 관련 산출물을 직접 읽으세요.\n"
            "이번 역할에 합의된 범위와 완료 조건, 실제 산출물이 일치하는지 독립 검수하세요. "
            "실제로 확인한 결과와 남은 문제를 한국어로 요약하세요. 역할이 맡지 않은 다음 단계는 평가하지 않습니다.\n"
            "산출물이나 근거가 없거나 치명적인 문제가 있으면 approved=false로 답하세요. 파일은 변경하지 마세요."
        )
        if request:
            prompt += f"\n일회성 요청: {request['task']}\n이 요청의 범위와 완료 조건: {request['instructions']}"
        process = subprocess.run(
            [*codex_command(executable, root, "read-only"), "--output-schema", str(schema_path),
             "--output-last-message", str(output_path), "-"],
            cwd=root, env=env, input=prompt, text=True, timeout=10 * 60, stdout=subprocess.DEVNULL,
        )
        if process.returncode or not output_path.is_file():
            raise ValueError("지휘자 검수의 결과를 받지 못했습니다.")
        data = json.loads(output_path.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or type(data.get("approved")) is not bool
                or not isinstance(data.get("summary"), str) or not data["summary"].strip()):
            raise ValueError("지휘자 검수 결과의 형식이 올바르지 않습니다.")
        return data


def record_review(root, flow, config, role, task, review):
    path = root / flow.CONTROL / "reviews.jsonl"
    if path.is_symlink():
        raise ValueError("심볼릭 링크 리뷰 파일에는 기록할 수 없습니다.")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | O_NOFOLLOW, 0o600),
                   "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"role": role, "task": task, **review}, ensure_ascii=False) + "\n")
    print(f"검수 · {flow.role_label(role, config)}: {review['summary']}", flush=True)


def save_review(root, flow, config, role, current, after, codex):
    try:
        review = review_role(root, role, codex)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        review = {"approved": False, "summary": str(exc)}
    record_review(root, flow, config, role, current["current_task"], review)
    if not review["approved"]:
        blocked = dict(after, status="BLOCKED", active_role=role, resume_role=current["resume_role"],
                       current_task=current["current_task"], last_updated_by="conductor")
        write_json(root / flow.CONTROL / "state.json", blocked)
    return review["approved"]


def run_temporary_role(root, flow, request):
    with project_lock(root, flow.CONTROL / "runner.lock"):
        config = flow.load_config(root)
        role, task = request.get("role"), request.get("task")
        prompt = flow.one_off_prompt(root, config, role, task, request.get("instructions"))
        control = root / flow.CONTROL
        protected = [control / f"{name}.json" for name in ("state", "config", "assignments", "setup", "dispatch")]
        before = {path: path.read_bytes() if path.is_file() else None for path in protected}
        codex = codex_subscription(root)
        executable, env = codex
        announcement = f"다음 작업을 임시 {flow.role_label(role, config)}(Codex-모델 미확인)에게 넘기겠습니다."
        print(announcement, flush=True)
        result = subprocess.run(
            [*codex_command(executable, root, "workspace-write"), "-"],
            cwd=root, env=env, input=prompt, text=True, timeout=30 * 60, capture_output=True,
        )
        changed = [path.name for path in protected if before[path] != (path.read_bytes() if path.is_file() else None)]
        if changed:
            raise ValueError("일회성 역할이 작업 설정을 변경했습니다. 확인이 필요한 파일: " + ", ".join(changed))
        if result.returncode:
            raise ValueError(f"임시 {flow.role_label(role, config)} 실행이 종료 코드 {result.returncode}로 멈췄습니다.")
        try:
            review = review_role(root, role, codex, request)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            review = {"approved": False, "summary": str(exc)}
        record_review(root, flow, config, role, task, review)
        return {
            "status": "TEMPORARY_DONE" if review["approved"] else "BLOCKED",
            "role": role, "announcement": announcement, "review": review,
            "summary": result.stdout.strip(), "handoff": "docs/handoff.md",
        }


def run_roles(root, flow, runner_command="python3 .ai_orchestrator/flow.py run"):
    root = Path(root).resolve()
    config = flow.load_config(root)
    state = flow.load_state(root, config)
    role = flow.next_role(root, config, state)
    if state["status"] == "DONE" and role not in ("setup_conductor", "merge"):
        print(f"작업 완료. 결과와 확인 사항은 {root / 'docs/handoff.md'}에 있습니다.")
        return 0
    if (state["status"] != "ACTIVE" or not flow.local_role(config, role)
            or not set(flow.installed_roles(config)).issubset(flow.load_assignments(root, config))):
        print(flow.handoff_guide(root, config, state, runner_command))
        return 0

    with project_lock(root, flow.CONTROL / "runner.lock"):
        return run_active_roles(root, flow, config, runner_command)


def run_active_roles(root, flow, config, runner_command):
    seen = set()
    codex = None
    for _ in range(20):
        current = flow.load_state(root, config)
        role = flow.next_role(root, config, current)
        if current["status"] == "DONE":
            print(f"작업 완료. 결과와 확인 사항은 {root / 'docs/handoff.md'}에 있습니다.")
            return 0
        if current["status"] != "ACTIVE" or not flow.local_role(config, role):
            print(flow.handoff_guide(root, config, current, runner_command))
            return 0
        if not current["current_task"].strip():
            raise ValueError("현재 작업 내용이 비어 있습니다. 지휘자에게 먼저 작업 요청을 보내세요.")
        step = (role, current["resume_role"], current["retry_count"], current["debugger_attempted"])
        if step in seen:
            raise ValueError(f"{flow.role_label(role, config)} 단계가 반복됩니다. 인계 기록을 확인하세요.")
        seen.add(step)
        if codex is None:
            codex = codex_subscription(root)
        executable, env = codex
        assignment = flow.load_assignments(root, config)[role]
        print(flow.handoff_announcement(config, role, assignment), flush=True)
        print(f"자동 실행: {flow.role_label(role, config)} · Codex CLI", flush=True)
        result = subprocess.run(
            [*codex_command(executable, root, "workspace-write"), "-"],
            cwd=root, env=env, input=role_prompt(flow, root, config, current, role),
            text=True, timeout=30 * 60,
        )
        if result.returncode:
            raise ValueError(f"{flow.role_label(role, config)} 실행이 종료 코드 {result.returncode}로 멈췄습니다. 위 결과를 확인하세요.")
        if flow.load_config(root) != config:
            raise ValueError("실행 도중 역할 설정이 바뀌었습니다. 저장된 상태를 확인하고 다시 실행하세요.")
        after = flow.load_state(root, config)
        if after["status"] != "BLOCKED" and (
            after == current or after["last_updated_by"] != role
        ):
            raise ValueError(f"{flow.role_label(role, config)}가 결과를 인계하지 않았습니다. 위 결과와 작업 상태를 확인하세요.")
        if after["status"] != "BLOCKED" and not save_review(root, flow, config, role, current, after, codex):
            print("검수에서 보완이 필요합니다. 지휘자에게 결과를 확인해 주세요.")
            return 1
    raise ValueError("한 번에 실행할 수 있는 단계 수를 넘었습니다. 인계 기록을 확인하세요.")
